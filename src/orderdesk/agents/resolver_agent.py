"""The bounded agent loop, shared by the Resolver agent (one order line) and the Linker agent (which order an
amendment is about). The tools are bound to the email's customer by the caller.

    START -> agent -> tools_condition -> tools (ToolNode) -> answered? -> END


- The final answer is one more tool, AgentProposal: ToolNode validates its arguments, and an invalid answer
  goes back to the model as an error it can fix.
- Unknown tools, bad arguments and tool failures (e.g. an ERP timeout) are answered as error messages, so the
  run goes on: the model can retry once or answer NONE. A failure's details stay in our logs, not in the prompt.
- At most MAX_MODEL_CALLS model calls: after that, the tools step goes to END (recursion_limit is only a safety
  net). The loop never checks the answer against the ERP: that is check_proposal, run by the caller.
- It returns an AgentRun: the proposal, how the loop ended (set by code, never by the model) and the whole
  conversation, which the evals read (tools called, tool errors, tokens).
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.prebuilt.tool_node import ToolInvocationError
from pydantic import BaseModel

from orderdesk.domain.resolution import AgentProposal
from orderdesk.llm.client import ChatLike, ToolBindable

log = logging.getLogger(__name__)

MAX_MODEL_CALLS = 8
TOOL_FAILED = (
    "This tool failed (a problem on our side). Call it once more at most: "
    "if it already failed before, it is down. Answer from the other tools, or NONE."
)
FINAL_ANSWER = AgentProposal.__name__

StopReason = Literal["answered", "no_proposal", "call_limit"]
Answer = TypeVar("Answer", bound=BaseModel)


@dataclass(frozen=True)
class AgentRun(Generic[Answer]):
    proposal: Answer | None  # NOT checked yet
    stop_reason: StopReason  # answered | no_proposal: text without a tool call | call_limit: MAX_MODEL_CALLS reached
    messages: list[AnyMessage]  # the whole conversation, kept even when the limit is hit


@dataclass(frozen=True)
class ToolCallReport:
    """One finished tool call, for the live demo view (the caller whitelists what is shown)."""

    tool: str
    args: dict
    result: str
    model_calls: int  # model calls so far, out of MAX_MODEL_CALLS


ToolCallListener = Callable[[ToolCallReport], None]


def report_new_tool_calls(messages: Sequence[AnyMessage], already_seen: int, listener: ToolCallListener) -> None:
    """Call listener for each ToolMessage after the first already_seen messages, with the call's arguments."""
    for position in range(already_seen, len(messages)):
        message = messages[position]
        if not isinstance(message, ToolMessage):
            continue
        earlier = messages[:position]
        args: dict = {}
        for previous in reversed(earlier):
            if isinstance(previous, AIMessage):
                args = next((call["args"] for call in previous.tool_calls if call["id"] == message.tool_call_id), {})
                break
        model_calls = sum(isinstance(item, AIMessage) for item in earlier)
        listener(ToolCallReport(message.name or "", args, str(message.content), model_calls))


@tool(FINAL_ANSWER, args_schema=AgentProposal, response_format="content_and_artifact")
def submit_answer(**fields: object) -> tuple[str, AgentProposal]:
    """Your final answer for this order line. Call it once, as your last step."""
    # content goes back to the model; artifact is the answer for our code (ToolMessage.artifact)
    return "Answer received.", AgentProposal.model_validate(fields)


def tool_error_reply(error: Exception) -> str:
    """What the model reads when a tool call fails. ToolNode alone would only answer bad arguments,
    and let any other exception (an ERP timeout) crash the whole run."""
    if isinstance(error, ToolInvocationError):  # the model's arguments were wrong: tell it exactly what
        return error.message
    log.warning("resolver tool failed: %r", error)
    return TOOL_FAILED


def answer_tool(schema: type[BaseModel], description: str) -> BaseTool:
    """The final-answer tool for an agent: its arguments are the answer, validated by ToolNode."""

    @tool(schema.__name__, args_schema=schema, response_format="content_and_artifact", description=description)
    def submit(**fields: object) -> tuple[str, BaseModel]:
        return "Answer received.", schema.model_validate(fields)

    return submit


def _answered(messages: Sequence[AnyMessage], answer_name: str = FINAL_ANSWER) -> BaseModel | None:
    """The answer, if the last tool round accepted a call of the answer tool."""
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):  # only look at the last tool round
            return None
        if message.name == answer_name and message.status == "success":
            return message.artifact
    return None


def _budget_spent(messages: Sequence[AnyMessage]) -> bool:
    return sum(isinstance(m, AIMessage) for m in messages) >= MAX_MODEL_CALLS


def build_agent(llm: ChatLike, tools: Sequence[BaseTool], answer: BaseTool = submit_answer):
    def agent(state: MessagesState) -> dict:
        return {"messages": [llm.invoke(state["messages"])]}

    def answered_or_continue(state: MessagesState) -> str:
        """After the tools: stop when an answer was accepted or the model calls are spent, else back to the model.
        The tools of the last allowed call still run, so an answer given on that call is kept."""
        messages = state["messages"]
        return END if _answered(messages, answer.name) or _budget_spent(messages) else "agent"

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode([*tools, answer], handle_tool_errors=tool_error_reply))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", tools_condition)  # tool calls -> "tools", none -> END
    builder.add_conditional_edges("tools", answered_or_continue, ["agent", END])
    return builder.compile()


def run_resolver_agent(
    llm: ToolBindable,
    tools: Sequence[BaseTool],
    system_prompt: str,
    user_prompt: str,
    metadata: dict | None = None,
    on_tool_call: ToolCallListener | None = None,
) -> AgentRun[AgentProposal]:
    """Run the Resolver loop for one line. The proposal is NOT checked yet.
    metadata: ids for tracing (tenant, email, line, reason). Never the sender address or customer name.
    on_tool_call: called after each tool call, as it happens (the demo's live bubbles)."""
    metadata = metadata or {}
    tags = ["resolver_agent", f"reason:{metadata.get('reason', 'unknown')}"]
    return run_agent(
        llm, tools, submit_answer, system_prompt, user_prompt, "resolver_agent", tags, metadata, on_tool_call
    )


def run_agent(
    llm: ToolBindable,
    tools: Sequence[BaseTool],
    answer: BaseTool,
    system_prompt: str,
    user_prompt: str,
    run_name: str,
    tags: list[str],
    metadata: dict,
    on_tool_call: ToolCallListener | None = None,
) -> AgentRun:
    """Run one bounded agent until it calls the answer tool, stops, or spends MAX_MODEL_CALLS."""
    graph = build_agent(llm.bind_tools([*tools, answer]), tools, answer)
    start = {"messages": [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]}
    config = {
        "recursion_limit": 2 * MAX_MODEL_CALLS + 2,  # safety net only: answered_or_continue stops first
        "run_name": run_name,
        "tags": tags,
        "metadata": metadata,
    }
    messages = start["messages"]
    seen = len(messages)
    try:  # stream, not invoke: the state after each step, so the messages survive GraphRecursionError
        for state in graph.stream(start, config, stream_mode="values"):
            messages = state["messages"]
            if on_tool_call is not None:
                report_new_tool_calls(messages, seen, on_tool_call)
            seen = len(messages)
    except GraphRecursionError:
        return AgentRun(None, "call_limit", messages)
    proposal = _answered(messages, answer.name)
    if proposal:
        return AgentRun(proposal, "answered", messages)
    stopped_after_tools = isinstance(messages[-1], ToolMessage)  # the budget, not the model, ended the loop
    return AgentRun(None, "call_limit" if stopped_after_tools else "no_proposal", messages)
