"""stream_graph: each step of the real graph becomes an event with whitelisted facts (fake LLMs, no network)."""

import contextlib
import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.domain.catalogue import Customer, Product
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.workflow import resolve_agent
from orderdesk.workflow.events import MAX_TOOL_TEXT, stream_graph, stream_writer, tool_call_facts
from orderdesk.workflow.graph import build_graph
from tests.factories import make_email
from tests.fakes import FakeLLM, FakeStorage
from tests.unit.test_resolver_agent import CATALOGUE as AGENT_CATALOGUE
from tests.unit.test_resolver_agent import SAME_AS_LAST_TIME, FakeAgentLLM, answer, call

BODY_SECRET = "livraison avant vendredi"  # in make_email()'s body: must never reach an event
SENDER = "showroom@bains-and-co.example"


class NoAgent:
    def bind_tools(self, tools):
        raise AssertionError("the agent must not run in this test")


class Recorder:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def __call__(self, event_type, node=None, facts=None, ms=None) -> None:
        self.events.append({"type": event_type, "node": node, "facts": facts or {}, "ms": ms})

    def steps(self) -> list[tuple[str, str | None]]:
        return [(event["type"], event["node"]) for event in self.events]

    def facts(self, event_type: str, node: str) -> dict:
        return next(e["facts"] for e in self.events if (e["type"], e["node"]) == (event_type, node))


def order_email():
    """A known customer, and the order line really is in the body (so Validate finds no issue)."""
    return make_email(body=f"Bonjour,\nPF60375 x 2\n{BODY_SECRET}.\nMerci")


def _order_graph(classify: FakeLLM | None = None):
    catalogue = MemoryCatalogue(
        [Product(code="PF60375", name="Mitigeur lavabo", family="Mitigeur", list_price=100.0)],
        {SENDER: Customer(id=1, name="Bains & Co")},
    )
    line = ExtractedLine(
        raw_text="PF60375 x 2", quantity=2, product=ProductInfo(kind="named", code_as_written="PF60375")
    )
    return build_graph(
        classify or FakeLLM(EmailClassification(evidence="2 mitigeurs", label="new_order", confidence="high")),
        FakeLLM(ExtractedOrder(po_number="4471", lines=[line])),
        FakeLLM(None),
        NoAgent(),
        "profile",
        FakeStorage(),
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=InMemorySaver(),
    )


def _config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}}


def test_each_node_is_reported_until_the_review_pause() -> None:
    sink = Recorder()

    paused = stream_graph(_order_graph(), {"email": order_email()}, _config("events-pause"), sink)

    assert paused is True
    assert sink.steps() == [
        ("node_started", "classification"),
        ("node_finished", "classification"),
        ("node_started", "new_order"),
        ("node_finished", "new_order"),
        ("node_started", "resolve"),
        ("node_finished", "resolve"),
        ("node_started", "validate"),
        ("node_finished", "validate"),
        ("node_started", "review"),
        ("waiting", "review"),
    ]
    assert sink.facts("node_finished", "classification") == {
        "label": "new_order",
        "confidence": "high",
        "also_contains": [],
    }
    assert sink.facts("node_finished", "new_order") == {"lines": 1, "po": "4471"}
    resolve = sink.facts("node_finished", "resolve")
    assert resolve["resolved"] == 1
    assert resolve["items"] == [{"line": 0, "code": "PF60375", "method": "exact_code", "reason": None}]
    assert sink.facts("node_finished", "validate") == {"lines": 1, "total": 200.0, "issues": 0}
    assert sink.facts("waiting", "review") == {"gate": "review"}
    assert all(isinstance(e["ms"], int) and e["ms"] >= 0 for e in sink.events if e["type"] != "node_started")


def test_the_resumed_review_reports_the_write_and_the_reply_gate() -> None:
    graph = _order_graph()
    stream_graph(graph, {"email": order_email()}, _config("events-resume"), Recorder())
    sink = Recorder()

    paused = stream_graph(graph, Command(resume={"action": "approve", "reviewer": "r"}), _config("events-resume"), sink)

    assert paused is True
    assert sink.facts("node_finished", "review") == {
        "decision": "approve",
        "changes": 0,
        "total": 200.0,
        "by": "r",
        "role": None,
    }
    assert sink.facts("node_finished", "write_draft")["quotation"].startswith("DRAFT-")
    assert sink.facts("node_finished", "draft_reply") == {
        "language": "fr",
        "kind": "confirmation",
        "drafted_by": "template",
    }
    assert sink.steps()[-1] == ("waiting", "reply_gate")

    done = Recorder()
    assert (
        stream_graph(graph, Command(resume={"action": "discard", "reviewer": "r"}), _config("events-resume"), done)
        is False
    )
    assert done.facts("node_finished", "reply_gate") == {"decision": "discard"}
    assert done.steps()[-1] == ("finished", None)


def test_events_never_carry_the_email_text_or_the_sender() -> None:
    sink = Recorder()
    stream_graph(_order_graph(), {"email": order_email()}, _config("events-privacy"), sink)

    dumped = json.dumps(sink.events, default=str)
    assert BODY_SECRET not in dumped
    assert SENDER not in dumped
    assert "PF60375 x 2" not in dumped  # the client's own wording of the line


def test_a_failing_node_is_reported_without_its_message_then_raised() -> None:
    sink = Recorder()
    failing = FakeLLM(RuntimeError("provider said: secret detail"))

    with pytest.raises(RuntimeError, match="secret detail"):
        stream_graph(_order_graph(failing), {"email": order_email()}, _config("events-fail"), sink)

    assert sink.steps() == [("node_started", "classification"), ("node_failed", "classification")]
    assert "secret detail" not in json.dumps(sink.events, default=str)


def _agent_graph():
    agent = FakeAgentLLM(call("find_past_orders", limit=3), answer("CAR-35"))
    return build_graph(
        FakeLLM(EmailClassification(evidence="commande", label="new_order", confidence="high")),
        FakeLLM(ExtractedOrder(lines=[SAME_AS_LAST_TIME])),
        FakeLLM(None),
        agent,
        "profile",
        FakeStorage(),
        AGENT_CATALOGUE,
        AGENT_CATALOGUE,
        AGENT_CATALOGUE,
        AGENT_CATALOGUE,
        AGENT_CATALOGUE,
        checkpointer=InMemorySaver(),
    )


def _agent_run(thread: str) -> Recorder:
    sink = Recorder()
    email = make_email(sender="contact@bains-and-co.example")
    stream_graph(_agent_graph(), {"email": email}, _config(thread), sink)
    return sink


def test_agent_tool_calls_are_reported_inside_the_agent_step() -> None:
    sink = _agent_run("events-agent")

    steps = sink.steps()
    start, end = steps.index(("node_started", "resolve_agent")), steps.index(("node_finished", "resolve_agent"))
    calls = [e["facts"] for e in sink.events[start:end] if e["type"] == "tool_call"]
    assert [(c["tool"], c["call"], c["max_calls"], c["line"]) for c in calls] == [
        ("find_past_orders", 1, 8, 0),
        ("AgentProposal", 2, 8, 0),
    ]
    assert calls[0]["args"] == {"limit": "3"}
    assert "SO-2291" in calls[0]["result"]
    assert sink.facts("node_finished", "resolve_agent")["items"][0]["method"] == "agent"


def test_tool_calls_are_still_reported_inside_the_fresh_tracing_context(monkeypatch) -> None:
    # RESOLVER_AGENT_TRACING=true runs the agent inside an EMPTY contextvars.Context() (agent-only traces).
    # get_stream_writer() would find no graph run there: the writer is taken before, so the bubbles still arrive.
    monkeypatch.setattr(resolve_agent, "agent_tracing", lambda: True)
    monkeypatch.setattr(resolve_agent, "tracing_context", lambda **_kwargs: contextlib.nullcontext())  # no network

    sink = _agent_run("events-agent-fresh-context")

    assert [e["facts"]["tool"] for e in sink.events if e["type"] == "tool_call"] == [
        "find_past_orders",
        "AgentProposal",
    ]


def test_tool_call_facts_are_whitelisted_and_short() -> None:
    chunk = {
        "type": "tool_call",
        "tool": "search_catalogue",
        "args": {f"k{i}": "x" * 500 for i in range(8)},
        "result": "y" * 500,
        "call": 3,
        "max_calls": 8,
        "line": 1,
        "customer": "must not pass",
    }

    facts = tool_call_facts(chunk)

    assert set(facts) == {"line", "tool", "args", "result", "call", "max_calls"}
    assert len(facts["args"]) == 5
    assert all(len(value) == MAX_TOOL_TEXT for value in facts["args"].values())
    assert len(facts["result"]) == MAX_TOOL_TEXT


def test_the_stream_writer_is_a_no_op_outside_a_graph_run() -> None:
    stream_writer()({"type": "tool_call"})  # must not raise


def test_amendment_steps_show_the_order_and_the_change_never_the_evidence() -> None:
    from orderdesk.domain.orders import ClientOrder, LinkedOrder
    from orderdesk.workflow.events import node_facts

    order = ClientOrder(order_id="DRAFT-0003", state="draft", date="2026-12-14", lines=[])
    linked = LinkedOrder(order=order, found_by="agent", evidence="the client wrote: ma dernière commande")

    assert node_facts("link_agent", {"linked_order": linked, "link_needs_agent": False}) == {
        "found": True,
        "order": "DRAFT-0003",
        "state": "draft",
        "by": "agent",
    }
    assert node_facts("link", {"link_needs_agent": True, "link_problem": "no reference"}) == {
        "found": False,
        "ask_agent": True,
    }
    assert node_facts("read_changes", {"link_problem": "the model found no change to make"}) == {"change": None}
