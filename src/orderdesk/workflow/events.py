"""Run the graph step by step and report each step as an event (for the live demo view).

graph.stream(..., stream_mode=["tasks", "custom"]) tells us, as it happens:
  - "tasks":  a node started (the chunk has "input"), or finished (it has "result", "error", "interrupts");
  - "custom": a message a node sent itself with get_stream_writer() (agent tool calls, LLM calls).

Facts are WHITELISTED here, per node: labels, counts, codes, totals. Never the email body, the sender's address,
the client's own wording or an error message (it can contain anything): the events go to the browser.
"""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
from typing import Any

from langgraph.config import get_config, get_stream_writer

from orderdesk.llm.client import LlmCall

EventSink = Callable[..., None]  # sink(event_type, node=None, facts=None, ms=None)
MAX_LISTED_LINES = 20
MAX_TOOL_TEXT = 120
TOOL_CALL = "tool_call"
LLM_CALL = "llm_call"
LLM_CALL_FACTS = ("task", "provider", "model", "ok", "attempts", "fallback", "ms", "tokens_in", "tokens_out")
GATES = {"review": "review", "reply_gate": "reply"}


def _get(value: Any, name: str) -> Any:
    """A field of a Pydantic model or of a dict (results can be either, e.g. after a checkpoint round-trip)."""
    if value is None:
        return None
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= MAX_TOOL_TEXT else text[: MAX_TOOL_TEXT - 1] + "…"


def _resolution_facts(resolved: Any) -> dict:
    lines = _get(resolved, "lines") or []
    listed = []
    for line in lines[:MAX_LISTED_LINES]:
        product = _get(line, "product")
        listed.append(
            {
                "line": _get(line, "line_index"),
                "code": _get(product, "code"),
                "method": _get(line, "method"),
                "reason": _get(line, "reason"),
            }
        )
    resolved_count = sum(1 for line in lines if _get(line, "status") == "resolved")
    return {"resolved": resolved_count, "lines": len(lines), "items": listed}


def _draft_facts(draft: Any) -> dict:
    lines = _get(draft, "lines") or []
    issues = len(_get(draft, "order_issues") or []) + sum(len(_get(line, "issues") or []) for line in lines)
    facts = {"lines": len(lines), "total": _get(draft, "total"), "issues": issues}
    duplicate_of = _duplicate_of(draft)
    if duplicate_of is not None:
        facts["duplicate_of"] = duplicate_of
    return facts


def _duplicate_of(draft: Any) -> str | None:
    """The order this one may repeat (an order id: safe to show), from the latest duplicate issue."""
    found = [
        _get(issue, "order_id")
        for issue in _get(draft, "order_issues") or []
        if _get(issue, "kind") in {"po_already_used", "possible_duplicate"}
    ]
    return found[-1] if found else None


def node_facts(node: str, update: dict) -> dict:
    """The few facts the browser may show for a finished node. Unknown nodes show none."""
    if node == "classification":
        found = update.get("classification")
        return {
            "label": _get(found, "label"),
            "confidence": _get(found, "confidence"),
            "also_contains": list(_get(found, "also_contains") or []),
        }
    if node in {"new_order", "quote_request"}:
        order = update.get("extracted_order")
        return {"lines": len(_get(order, "lines") or []), "po": _get(order, "po_number")}
    if node in {"resolve", "choose", "resolve_agent"}:
        return _resolution_facts(update.get("resolved_order"))
    if node == "validate":
        return _draft_facts(update.get("draft_order"))
    if node == "review":
        decision = update.get("review_decision")
        facts = {
            "decision": _get(decision, "action"),
            "changes": len(_get(decision, "changes") or []),
            "by": _get(decision, "reviewer"),
            "role": _get(decision, "role"),
        }
        approved = update.get("approved_order")
        if approved is not None:
            facts["total"] = _get(approved, "total")
        return facts
    if node == "handoff":  # the summary and the order note stay out: they can quote the client
        note = update.get("handoff")
        facts = {"team": _get(note, "team"), "priority": _get(note, "priority"), "written_by": _get(note, "written_by")}
        if _get(note, "order_id"):
            facts.update(order=_get(note, "order_id"), order_state=_get(note, "order_state"))
        return facts
    if node in {"link", "link_agent"}:  # the order found (its id and state), never the evidence (client text)
        linked = update.get("linked_order")
        order = _get(linked, "order")
        if order is None:
            return {"found": False, "ask_agent": bool(update.get("link_needs_agent"))}
        return {
            "found": True,
            "order": _get(order, "order_id"),
            "state": _get(order, "state"),
            "by": _get(linked, "found_by"),
        }
    if node == "read_changes":
        kind = update.get("change_kind")
        if kind is None:
            return {"change": None}
        if kind == "cancel":
            draft = update.get("draft_order")
            return {"change": kind, "lines": len(_get(draft, "lines") or []), "total": _get(draft, "total")}
        return {"change": kind, "lines": len(_get(update.get("extracted_order"), "lines") or [])}
    if node == "write_draft":
        if update.get("review_notice"):  # a duplicate appeared: nothing written, the order is back at review
            return {"quotation": None, "duplicate_of": _duplicate_of(update.get("draft_order"))}
        return {"quotation": update.get("erp_quotation_id"), "action": update.get("erp_action")}
    if node == "learn":
        return {"learned": update.get("learned_aliases", 0), "forgotten": update.get("forgotten_aliases", 0)}
    if node == "draft_reply":
        reply = update.get("reply_draft")
        return {
            "language": _get(reply, "language"),
            "kind": _get(reply, "kind"),
            "drafted_by": _get(reply, "drafted_by"),
        }
    if node == "reply_gate":
        return {"decision": _get(update.get("reply_decision"), "action")}
    return {}


def waiting_facts(node: str, value: Any) -> dict:
    """A human gate: which one, who submitted changes for approval, and how many problems the last answer had."""
    facts: dict = {"gate": GATES.get(node, node)}
    if isinstance(value, dict):
        if value.get("submitted_by"):
            facts["submitted_by"] = value["submitted_by"]
        if value.get("errors"):
            facts["refused"] = len(value["errors"])
    return facts


def tool_call_facts(chunk: dict) -> dict:
    """The whitelisted part of an agent tool-call message (see resolve_agent.report_tool_call)."""
    args = chunk.get("args") or {}
    return {
        "line": chunk.get("line"),
        "tool": chunk.get("tool"),
        "args": {str(key): _short(value) for key, value in list(args.items())[:5]},
        "result": _short(chunk.get("result", "")),
        "call": chunk.get("call"),
        "max_calls": chunk.get("max_calls"),
    }


def llm_call_facts(chunk: dict) -> dict:
    """The whitelisted part of an LLM call message: names and numbers only."""
    return {key: chunk.get(key) for key in LLM_CALL_FACTS}


_llm_call_route: ContextVar[tuple[Callable[[dict], None], str] | None] = ContextVar("llm_call_route", default=None)


@contextmanager
def llm_calls_reported_to(write: Callable[[dict], None], node: str) -> Iterator[None]:
    """Route LLM call events to `write` for code that runs outside the node's own context (the agents)."""
    token = _llm_call_route.set((write, node))
    try:
        yield
    finally:
        _llm_call_route.reset(token)


def _current_node() -> str | None:
    try:
        return get_config().get("metadata", {}).get("langgraph_node")
    except RuntimeError:
        return None


def report_llm_call(call: LlmCall) -> None:
    """Send one LLM call to the live view of the graph run it belongs to; nothing outside a graph run."""
    route = _llm_call_route.get()
    write, node = route if route is not None else (stream_writer(), _current_node())
    write({"type": LLM_CALL, "node": node, **asdict(call)})


def stream_writer() -> Callable[[dict], None]:
    """LangGraph's writer for custom stream messages, or a no-op outside a graph run (e.g. a node unit test)."""
    try:
        return get_stream_writer()
    except RuntimeError:
        return lambda _chunk: None


def stream_graph(graph, graph_input, config: dict, sink: EventSink) -> bool:
    """Run (or resume) the graph, reporting every step to sink. Returns True if it paused at a human gate.
    An error is reported as node_failed (no message: it can contain anything), then raised as before."""
    started: dict[str, float] = {}
    paused = False
    for mode, chunk in graph.stream(graph_input, config, stream_mode=["tasks", "custom"]):
        if mode == "custom":
            if isinstance(chunk, dict) and chunk.get("type") == TOOL_CALL:
                sink(TOOL_CALL, chunk.get("node"), tool_call_facts(chunk))
            elif isinstance(chunk, dict) and chunk.get("type") == LLM_CALL:
                sink(LLM_CALL, chunk.get("node"), llm_call_facts(chunk))
            continue
        name = chunk["name"]
        if "input" in chunk:  # a node started
            started[chunk["id"]] = time.monotonic()
            sink("node_started", name)
            continue
        begun = started.pop(chunk["id"], None)
        ms = round((time.monotonic() - begun) * 1000) if begun is not None else None
        if chunk.get("error") is not None:
            sink("node_failed", name, {}, ms)
        elif chunk.get("interrupts"):
            paused = True
            sink("waiting", name, waiting_facts(name, chunk["interrupts"][0].get("value")), ms)
        else:
            sink("node_finished", name, node_facts(name, chunk.get("result") or {}), ms)
    if not paused:
        sink("finished")
    return paused
