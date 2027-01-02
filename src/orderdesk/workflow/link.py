"""Amendments and cancellations: find the client's order, then read what they want changed.

    link (code: a reference in the email)  --one order-->  after_link
         \\--none or several, the client has orders-->  link_agent (Linker agent, checked by code) --> after_link
    after_link: a DRAFT -> read_changes; a confirmed, cancelled or unknown order -> hand-off (no write)
    read_changes: a cancellation -> review; an amendment -> resolve (the same ladder as a new order) -> validate
    -> review; nothing clear -> hand-off

OrderDesk only changes its own draft quotations, and only after a person approves. A confirmed order is never
changed: a colleague gets a note naming it.
"""

import logging
from collections.abc import Callable
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage

from orderdesk.agents.linker_tools import make_linker_tools
from orderdesk.agents.resolver_agent import MAX_MODEL_CALLS, ToolCallReport, answer_tool, run_agent
from orderdesk.catalogue.ports import ErpPort, OrderBook, ProductSearch
from orderdesk.catalogue.text import code_key
from orderdesk.checks.changes import current_draft, read_changes
from orderdesk.checks.link import check_link_proposal, orders_named_in, reference_keys
from orderdesk.domain.orders import LinkedOrder, LinkProposal, OrderChanges
from orderdesk.llm.client import AllProvidersFailed, ChatLike, ToolBindable
from orderdesk.prompts import linker_agent
from orderdesk.prompts import read_changes as read_changes_prompt
from orderdesk.workflow.events import TOOL_CALL, stream_writer
from orderdesk.workflow.state import WorkflowState

log = logging.getLogger(__name__)

ORDERS_READ = 20  # the client's most recent orders, searched for a reference
NO_ANSWER = {
    "no_proposal": "the agent stopped without an answer",
    "call_limit": f"the agent gave no answer after {MAX_MODEL_CALLS} model calls",
}
LINK_ANSWER = answer_tool(
    LinkProposal, "Your final answer: the order this email is about, or NONE. Call it once, as your last step."
)


def after_link(state: WorkflowState) -> Literal["link_agent", "read_changes", "handoff"]:
    linked = state.linked_order
    if linked is None:
        return "link_agent" if state.link_needs_agent else "handoff"
    return "read_changes" if linked.order.state == "draft" else "handoff"


def after_read_changes(state: WorkflowState) -> Literal["review", "resolve", "handoff"]:
    if state.change_kind == "cancel":
        return "review"
    return "resolve" if state.change_kind == "amend" else "handoff"


def make_link_node(erp: ErpPort, book: OrderBook) -> Callable[[WorkflowState], dict]:
    def link(state: WorkflowState) -> dict:
        customer = erp.find_customer(state.email.sender)
        if customer is None:
            return {"link_problem": "the sender is not a known client"}
        orders = book.client_orders(customer.id, ORDERS_READ)
        if not orders:
            return {"link_problem": "this client has no orders"}
        text = f"{state.email.subject}\n{state.email.body}"
        named = orders_named_in(text, orders)
        if len(named) == 1:
            order = named[0]
            if code_key(order.order_id) in reference_keys(text):
                evidence = f"the email names {order.order_id}"
            else:
                evidence = f"the email names the client ref {order.client_ref}"
            return {"linked_order": LinkedOrder(order=order, found_by="reference", evidence=evidence)}
        if named:
            ids = ", ".join(order.order_id for order in named)
            return {"link_needs_agent": True, "link_problem": f"the email names several orders: {ids}"}
        return {"link_needs_agent": True, "link_problem": "the email names no order reference"}

    return link


def make_link_agent_node(llm: ToolBindable, profile: str, erp: ErpPort, book: OrderBook):
    system_prompt = linker_agent.build_system_prompt(profile, MAX_MODEL_CALLS)

    def link_agent(state: WorkflowState) -> dict:
        customer = erp.find_customer(state.email.sender)
        if customer is None or state.classification is None:
            raise ValueError("the Linker agent needs a known client and a classification")
        write = stream_writer()

        def report(call: ToolCallReport) -> None:
            write(
                {
                    "type": TOOL_CALL,
                    "node": "link_agent",
                    "line": None,
                    "tool": call.tool,
                    "args": call.args,
                    "result": call.result,
                    "call": call.model_calls,
                    "max_calls": MAX_MODEL_CALLS,
                }
            )

        user_prompt = linker_agent.build_user_prompt(
            state.email, state.classification.label, state.link_problem or "none"
        )
        ids = {"tenant_id": state.email.tenant_id, "email_id": state.email.email_id}
        done = {"link_needs_agent": False}
        try:
            run = run_agent(
                llm,
                make_linker_tools(book, customer),  # built here: bound to THIS email's client only
                LINK_ANSWER,
                system_prompt,
                user_prompt,
                "linker_agent",
                ["linker_agent"],
                ids,
                report,
            )
        except AllProvidersFailed as error:
            log.warning("linker agent could not run for tenant %s email %s: %s", *ids.values(), error)
            return {**done, "link_problem": "the Linker agent could not run (LLM providers failed)"}
        if run.proposal is None:
            return {**done, "link_problem": NO_ANSWER[run.stop_reason]}
        order, problem = check_link_proposal(run.proposal, customer, book)
        if order is None:
            log.info("linker agent answer not used for tenant %s email %s: %s", *ids.values(), problem)
            return {**done, "link_problem": problem}
        evidence = run.proposal.evidence.strip()
        return {**done, "linked_order": LinkedOrder(order=order, found_by="agent", evidence=evidence)}

    return link_agent


def make_read_changes_node(
    llm: ChatLike, profile: str, erp: ErpPort, search: ProductSearch
) -> Callable[[WorkflowState], dict]:
    system_prompt = read_changes_prompt.build_system_prompt(profile)

    def read_changes_node(state: WorkflowState) -> dict:
        linked = state.linked_order
        if linked is None or linked.order.state != "draft" or state.classification is None:
            raise ValueError("read_changes needs a linked draft order and a classification")
        customer = erp.find_customer(state.email.sender)
        if customer is None:
            raise ValueError("read_changes needs a known client")
        user_prompt = read_changes_prompt.build_user_prompt(state.email, state.classification.label, linked.order)
        output = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
        if not isinstance(output, OrderChanges):
            raise ValueError(f"the LLM gave no valid OrderChanges (got {output!r})")
        result = read_changes(linked.order, output, erp, search)
        if result.kind == "cancel":
            return {"draft_order": current_draft(linked.order, customer.id, erp), "change_kind": "cancel"}
        if result.kind == "amend":
            return {"extracted_order": result.lines, "change_marks": result.marks, "change_kind": "amend"}
        return {"link_problem": result.problem}

    return read_changes_node
