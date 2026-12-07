"""Approval limit and four-eyes rule: the function alone, then through the real Review node (fake LLMs, no network)."""

import pytest
from langgraph.types import Command
from pydantic import ValidationError

from orderdesk.checks.approval import FOUR_EYES_ABOVE, approval_problems
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.domain.review import ReviewDecision
from orderdesk.workflow.events import waiting_facts
from tests.factories import make_email
from tests.unit.test_review import KNOWN_EMAIL, make_review_graph

LEA = {"reviewer": "Léa", "role": "sales_assistant", "approval_limit": 1_000.0}
MARC = {"reviewer": "Marc", "role": "sales_manager", "approval_limit": None}
SMALL, BIG = 500.0, 1_500.0
EDIT_QTY = [{"line_index": 0, "quantity": 3}]


def decision(action: str, who: dict, changes: list[dict] | None = None) -> ReviewDecision:
    return ReviewDecision.model_validate({"action": action, **who, "changes": changes or []})


def test_a_total_within_the_limit_and_the_threshold_is_approved() -> None:
    assert approval_problems(decision("approve", LEA, EDIT_QTY), SMALL, None) == []


def test_an_assistant_cannot_approve_above_their_limit() -> None:
    problems = approval_problems(decision("approve", LEA), BIG, None)

    assert len(problems) == 1
    assert "above your approval limit" in problems[0]


def test_a_manager_has_no_limit() -> None:
    assert approval_problems(decision("approve", MARC), BIG, None) == []


def test_above_the_threshold_whoever_changes_cannot_approve() -> None:
    problems = approval_problems(decision("approve", MARC, EDIT_QTY), BIG, None)

    assert len(problems) == 1
    assert "four-eyes" in problems[0]


def test_above_the_threshold_nobody_approves_their_own_submission() -> None:
    problems = approval_problems(decision("approve", MARC), BIG, submitted_by="Marc")

    assert len(problems) == 1
    assert "submitted yourself" in problems[0]


def test_someone_else_approves_a_submission() -> None:
    assert approval_problems(decision("approve", MARC), BIG, submitted_by="Léa") == []


def test_below_the_threshold_the_submitter_may_approve_it() -> None:
    assert approval_problems(decision("approve", LEA), FOUR_EYES_ABOVE, submitted_by="Léa") == []


def test_rejects_are_never_refused() -> None:
    reject = ReviewDecision.model_validate({"action": "reject", **LEA, "reason": "other"})

    assert approval_problems(reject, BIG, submitted_by="Léa") == []


def test_only_a_reject_takes_a_reason() -> None:
    with pytest.raises(ValidationError, match="only a reject"):
        ReviewDecision.model_validate({"action": "submit", **LEA, "reason": "other"})


def test_waiting_facts_show_who_submitted_and_how_many_refusals() -> None:
    value = {"kind": "review", "draft": {"lines": ["must not pass"]}, "errors": ["a", "b"], "submitted_by": "Léa"}

    assert waiting_facts("review", value) == {"gate": "review", "submitted_by": "Léa", "refused": 2}
    assert waiting_facts("review", {"kind": "review", "errors": []}) == {"gate": "review"}


# --- through the graph: PF60375 at 175.00, so 7 pieces = 1,225.00 (above the limit and the threshold) ---


def _paused_graph(thread: str, quantity: int = 7):
    line = ExtractedLine(
        raw_text=f"PF60375 x {quantity}",
        quantity=quantity,
        product=ProductInfo(kind="named", code_as_written="PF60375"),
    )
    graph = make_review_graph(ExtractedOrder(lines=[line]))
    config = {"configurable": {"thread_id": thread}}
    graph.invoke({"email": make_email(sender=KNOWN_EMAIL)}, config)
    return graph, config


def _answer(graph, config, action: str, who: dict, changes: list[dict] | None = None) -> dict:
    return graph.invoke(Command(resume={"action": action, **who, "changes": changes or []}), config)


def _waiting(result: dict) -> dict:
    assert "__interrupt__" in result, "the draft should still be waiting"
    return result["__interrupt__"][0].value


def test_the_assistant_is_refused_then_the_manager_approves() -> None:
    graph, config = _paused_graph("approval-refused")

    refused = _waiting(_answer(graph, config, "approve", LEA))
    approved = _answer(graph, config, "approve", MARC)

    assert "above your approval limit" in refused["errors"][0]
    assert approved["approved_order"].total == 1_225.0
    assert approved["review_decision"].reviewer == "Marc"


def test_the_assistant_submits_changes_and_the_manager_approves_them() -> None:
    graph, config = _paused_graph("approval-submit", quantity=2)
    eight = [{"line_index": 0, "quantity": 8}]

    waiting = _waiting(_answer(graph, config, "submit", LEA, eight))
    approved = _answer(graph, config, "approve", MARC)

    assert waiting["submitted_by"] == "Léa"
    assert waiting["errors"] == []
    assert waiting["draft"]["lines"][0]["quantity"] == 8
    assert approved["approved_order"].total == 1_400.0
    assert approved["approved_order"].lines[0].quantity == 8


def test_the_manager_cannot_change_and_approve_above_the_threshold() -> None:
    graph, config = _paused_graph("approval-four-eyes-change", quantity=2)

    refused = _waiting(_answer(graph, config, "approve", MARC, [{"line_index": 0, "quantity": 8}]))

    assert "four-eyes" in refused["errors"][0]


def test_nobody_approves_their_own_submission_above_the_threshold() -> None:
    graph, config = _paused_graph("approval-own-submission")

    _waiting(_answer(graph, config, "submit", MARC))
    refused = _waiting(_answer(graph, config, "approve", MARC))
    approved = _answer(graph, config, "approve", {**LEA, "reviewer": "Léa", "approval_limit": None})

    assert "submitted yourself" in refused["errors"][0]
    assert approved["approved_order"].total == 1_225.0


def test_the_assistant_changes_and_approves_below_the_threshold() -> None:
    graph, config = _paused_graph("approval-small", quantity=2)

    approved = _answer(graph, config, "approve", LEA, [{"line_index": 0, "quantity": 3}])

    assert approved["approved_order"].total == 525.0


def test_a_submit_with_a_bad_change_keeps_the_old_draft() -> None:
    graph, config = _paused_graph("approval-bad-submit", quantity=2)

    waiting = _waiting(_answer(graph, config, "submit", LEA, [{"line_index": 5, "quantity": 1}]))

    assert waiting["errors"]
    assert "submitted_by" not in waiting
    assert waiting["draft"]["lines"][0]["quantity"] == 2
