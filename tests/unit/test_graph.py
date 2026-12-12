"""The graph wiring: classification routes to the right branch, and branch updates fit WorkflowState."""

import importlib
from unittest.mock import patch

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.domain.catalogue import Product
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.domain.resolution import CandidateChoice
from orderdesk.domain.review import ReviewDecision
from orderdesk.workflow.graph import after_review, build_graph
from tests.factories import make_email
from tests.fakes import FakeLLM, FakeStorage

PROFILE = "ACME Robinetterie sells taps and shower systems."
CATALOGUE = MemoryCatalogue(
    [
        Product(code="PF60375", name="Mitigeur lavabo", family="Mitigeur lavabo"),
        Product(code="PF60380", name="Mitigeur bain-douche", family="Mitigeur bain-douche"),
    ]
)


def classified_as(label: str) -> FakeLLM:
    return FakeLLM(EmailClassification(evidence="2 mitigeurs Profilo", label=label, confidence="high"))


class NoAgent:
    def bind_tools(self, tools):
        raise AssertionError("the agent must not run in this test")


def make_graph(
    classify_llm: FakeLLM,
    extract_llm: FakeLLM,
    choose_llm: FakeLLM | None = None,
    agent_llm=None,
):
    agent_llm = agent_llm or NoAgent()
    choose_llm = choose_llm or FakeLLM(None)  # fails if called: most tests must not reach the choice step
    return build_graph(
        classify_llm,
        extract_llm,
        choose_llm,
        agent_llm,
        PROFILE,
        FakeStorage(),
        CATALOGUE,
        CATALOGUE,
        CATALOGUE,
        CATALOGUE,
        CATALOGUE,
        checkpointer=InMemorySaver(),
    )


def test_new_order_goes_through_extract_then_resolve() -> None:
    line = ExtractedLine(
        raw_text="PF60375 x 2", quantity=2, product=ProductInfo(kind="named", code_as_written="PF60375")
    )
    extracted = ExtractedOrder(po_number="4471", lines=[line])
    graph = make_graph(classified_as("new_order"), FakeLLM(extracted))

    result = graph.invoke(
        {"email": make_email()},
        {"configurable": {"thread_id": "graph-new-order"}},
    )

    assert result["extracted_order"] == extracted
    assert result["resolved_order"].lines[0].product.code == "PF60375"


def pending_reply(graph, thread_id: str) -> dict:
    snapshot = graph.get_state({"configurable": {"thread_id": thread_id}})
    [task] = [task for task in snapshot.tasks if task.interrupts]
    assert task.name == "reply_gate"
    return task.interrupts[0].value["reply"]


def test_a_quote_request_is_priced_and_waits_at_the_reply_gate_without_review() -> None:
    line = ExtractedLine(
        raw_text="PF60375 x 2", quantity=2, product=ProductInfo(kind="named", code_as_written="PF60375")
    )
    extract_llm = FakeLLM(ExtractedOrder(lines=[line]))
    graph = make_graph(classified_as("quote_request"), extract_llm)

    graph.invoke({"email": make_email()}, {"configurable": {"thread_id": "graph-quote"}})

    assert "Extract the products this client asks a price for" in extract_llm.calls[0][1].content
    reply = pending_reply(graph, "graph-quote")
    assert reply["kind"] == "quote"
    assert "PF60375 Mitigeur lavabo" in reply["body"]
    values = graph.get_state({"configurable": {"thread_id": "graph-quote"}}).values
    assert values.get("review_decision") is None and values.get("erp_quotation_id") is None


@pytest.mark.parametrize("label", ["after_sales", "amendment", "cancellation", "other"])
def test_other_intents_are_handed_off_with_an_acknowledgement(label: str) -> None:
    extract_llm = FakeLLM(None)  # fails if called
    graph = make_graph(classified_as(label), extract_llm)

    graph.invoke({"email": make_email()}, {"configurable": {"thread_id": f"graph-{label}"}})

    assert extract_llm.calls == []
    assert pending_reply(graph, f"graph-{label}")["kind"] == "acknowledgement"
    handoff = graph.get_state({"configurable": {"thread_id": f"graph-{label}"}}).values["handoff"]
    assert (handoff.label, handoff.written_by) == (label, "code")


def test_an_uncertain_email_is_handed_off_as_triage() -> None:
    uncertain = FakeLLM(EmailClassification(evidence="2 mitigeurs", label="quote_request", confidence="low"))
    graph = make_graph(uncertain, FakeLLM(None))

    graph.invoke({"email": make_email()}, {"configurable": {"thread_id": "graph-triage"}})

    handoff = graph.get_state({"configurable": {"thread_id": "graph-triage"}}).values["handoff"]
    assert (handoff.label, handoff.team) == ("triage", "sales")


def test_ambiguous_lines_go_through_the_llm_choice() -> None:
    line = ExtractedLine(raw_text="2 mitigeurs", quantity=2, product=ProductInfo(kind="named", text="mitigeurs"))
    choose_llm = FakeLLM(CandidateChoice(evidence="salle de bain", code="PF60380"))
    graph = make_graph(classified_as("new_order"), FakeLLM(ExtractedOrder(lines=[line])), choose_llm)

    result = graph.invoke(
        {"email": make_email()},
        {"configurable": {"thread_id": "graph-choice"}},
    )

    assert len(choose_llm.calls) == 1
    assert result["resolved_order"].lines[0].method == "llm_choice"


def test_after_review_routes_approve_reject_notify_and_silent_reject() -> None:
    approved = DraftOrder(customer_id=1, po_number=None, lines=[], total=0)
    assert after_review(make_email_state(approved_order=approved)) == "write_draft"
    cannot_fulfil = ReviewDecision(action="reject", reviewer="r", reason="cannot_fulfil")
    duplicate = ReviewDecision(action="reject", reviewer="r", reason="duplicate")
    assert after_review(make_email_state(review_decision=cannot_fulfil)) == "draft_reply"
    assert after_review(make_email_state(review_decision=duplicate)) == "__end__"


def make_email_state(**changes):
    values = {"email": make_email(), **changes}
    from orderdesk.workflow.state import WorkflowState

    return WorkflowState(**values)


def test_importing_app_does_not_load_settings() -> None:
    import orderdesk.workflow.app as app

    # reload re-imports the names from the patched modules, so any call at import time hits a patch
    with (
        patch("orderdesk.config.load_settings", side_effect=AssertionError("settings loaded at import")),
        patch("orderdesk.llm.client.make_fallback_llm", side_effect=AssertionError("LLM built at import")),
        patch("orderdesk.llm.client.make_fallback_chat", side_effect=AssertionError("LLM built at import")),
        patch("orderdesk.workflow.graph.build_graph", side_effect=AssertionError("graph built at import")),
    ):
        importlib.reload(app)
    importlib.reload(app)  # restore the real names for the other tests
