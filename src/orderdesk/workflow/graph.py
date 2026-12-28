from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from orderdesk.catalogue.ports import AliasStore, AliasWriter, ErpPort, ErpWriter, OrderBook, ProductSearch
from orderdesk.llm.client import ChatLike, ToolBindable
from orderdesk.storage import Storage
from orderdesk.workflow.choose import make_choose_node, needs_choice
from orderdesk.workflow.classification import make_classify_node
from orderdesk.workflow.handoff import make_handoff_node
from orderdesk.workflow.learn import make_learn_node
from orderdesk.workflow.link import (
    after_link,
    after_read_changes,
    make_link_agent_node,
    make_link_node,
    make_read_changes_node,
)
from orderdesk.workflow.new_order import make_extract_node
from orderdesk.workflow.reply import make_draft_reply_node, make_reply_gate_node
from orderdesk.workflow.resolve import make_resolve_node
from orderdesk.workflow.resolve_agent import make_resolve_agent_node, needs_agent
from orderdesk.workflow.review import make_review_node
from orderdesk.workflow.router import is_quote_request, route_email
from orderdesk.workflow.state import WorkflowState
from orderdesk.workflow.validate import make_validate_node
from orderdesk.workflow.write_draft import after_write_draft, make_write_draft_node


def after_resolve(state: WorkflowState) -> Literal["choose", "resolve_agent", "__end__"]:
    """Cheapest first: the one-call LLM choice for ambiguous lines, then the agent, else done."""
    return "choose" if needs_choice(state) == "choose" else needs_agent(state)


# Where each route of the classification goes. Everything OrderDesk does not process itself goes to a colleague
# through the hand-off. Amendments and cancellations first look for the order (link): only a draft is changed.
ROUTES = {
    "new_order": "new_order",
    "quote_request": "quote_request",
    "triage": "handoff",
    "amendment": "link",
    "cancellation": "link",
    "after_sales": "handoff",
    "other": "handoff",
}


def after_validate(state: WorkflowState) -> Literal["review", "draft_reply"]:
    """An order waits for approval; a request for prices goes straight to a priced reply (no ERP write)."""
    return "draft_reply" if is_quote_request(state) else "review"


def after_review(state: WorkflowState) -> Literal["write_draft", "draft_reply", "__end__"]:
    """Write when approved; draft a refusal when a reject must notify the client; otherwise stop."""
    if state.approved_order is not None:
        return "write_draft"
    if state.review_decision is not None and state.review_decision.notifies_client:
        return "draft_reply"
    return END


def build_graph(
    classify_llm: ChatLike,
    extract_llm: ChatLike,
    choose_llm: ChatLike,
    agent_llm: ToolBindable,
    profile: str,
    storage: Storage,
    erp: ErpPort,
    search: ProductSearch,
    aliases: AliasStore,
    writer: ErpWriter,
    alias_writer: AliasWriter,
    checkpointer: BaseCheckpointSaver | None = None,
    reply_llm: ChatLike | None = None,
    handoff_llm: ChatLike | None = None,
    changes_llm: ChatLike | None = None,
    orders: OrderBook | None = None,
) -> CompiledStateGraph:
    """The email workflow. Everything it needs is passed in: no API keys or files are touched at import.
    orders: all of the client's orders, drafts included (default: erp, when it implements OrderBook)."""
    book = orders if orders is not None else erp
    builder = StateGraph(WorkflowState)
    builder.add_node("classification", make_classify_node(classify_llm, profile))
    builder.add_node("new_order", make_extract_node(extract_llm, profile, storage))
    builder.add_node("quote_request", make_extract_node(extract_llm, profile, storage, request="quote"))
    builder.add_node("handoff", make_handoff_node(handoff_llm, profile))
    builder.add_node("link", make_link_node(erp, book))
    builder.add_node("link_agent", make_link_agent_node(agent_llm, profile, erp, book))
    builder.add_node("read_changes", make_read_changes_node(changes_llm or extract_llm, profile, erp, search))
    builder.add_node("resolve", make_resolve_node(erp, search, aliases))
    builder.add_node("choose", make_choose_node(choose_llm, profile))
    builder.add_node("resolve_agent", make_resolve_agent_node(agent_llm, profile, erp, search))
    builder.add_node("validate", make_validate_node(erp, book))
    builder.add_node("review", make_review_node(erp))
    builder.add_node("write_draft", make_write_draft_node(writer, erp, book))
    builder.add_node("learn", make_learn_node(alias_writer))
    builder.add_node("draft_reply", make_draft_reply_node(reply_llm, profile))
    builder.add_node("reply_gate", make_reply_gate_node())

    builder.add_edge(START, "classification")
    builder.add_conditional_edges("classification", route_email, ROUTES)
    builder.add_edge("new_order", "resolve")
    builder.add_edge("quote_request", "resolve")
    builder.add_edge("handoff", "draft_reply")
    link_targets = {"link_agent": "link_agent", "read_changes": "read_changes", "handoff": "handoff"}
    builder.add_conditional_edges("link", after_link, link_targets)
    builder.add_conditional_edges("link_agent", after_link, link_targets)
    builder.add_conditional_edges(
        "read_changes", after_read_changes, {"review": "review", "resolve": "resolve", "handoff": "handoff"}
    )
    builder.add_conditional_edges(
        "resolve",
        after_resolve,
        {"choose": "choose", "resolve_agent": "resolve_agent", END: "validate"},
    )
    builder.add_conditional_edges("choose", needs_agent, {"resolve_agent": "resolve_agent", END: "validate"})
    builder.add_edge("resolve_agent", "validate")
    builder.add_conditional_edges("validate", after_validate, {"review": "review", "draft_reply": "draft_reply"})
    builder.add_conditional_edges(
        "review",
        after_review,
        {"write_draft": "write_draft", "draft_reply": "draft_reply", END: END},
    )
    # A duplicate written while this order waited for review: back to review instead of writing.
    builder.add_conditional_edges("write_draft", after_write_draft, {"review": "review", "learn": "learn"})
    builder.add_edge("learn", "draft_reply")
    builder.add_edge("draft_reply", "reply_gate")
    builder.add_edge("reply_gate", END)
    return builder.compile(checkpointer=checkpointer)
