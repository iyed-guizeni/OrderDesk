from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest
from langsmith.utils import LangSmithConflictError

from orderdesk import feedback
from orderdesk.db import review_outcomes
from orderdesk.db.review_outcomes import StoredOutcome
from orderdesk.domain.review_outcome import LineOutcome
from orderdesk.feedback import LangSmithFeedback, feedback_items, make_send_feedback
from orderdesk.jobs.queue import SEND_FEEDBACK, Job

TRACE = UUID("12345678-1234-5678-1234-567812345678")


def _stored(outcome: str, lines: list[LineOutcome] | None = None) -> StoredOutcome:
    return StoredOutcome(
        email_id=42,
        trace_id=TRACE,
        reviewer="secret reviewer",
        created_at=datetime.now(UTC),
        outcome=outcome,
        po_number="PO-1",
        lines=lines or [],
    )


def test_feedback_items_for_outcomes() -> None:
    unchanged = _stored("approved_unchanged")
    corrected = _stored(
        "corrected",
        [
            LineOutcome(
                line_index=0,
                kind="quantity_changed",
                proposed_code="PF60375",
                final_code="PF60375",
                proposed_quantity=1,
                final_quantity=2,
                proposed_by="search",
            )
        ],
    )
    rejected = _stored("rejected")

    assert len(feedback_items(unchanged)) == 1
    corrected_items = feedback_items(corrected)
    assert [item["key"] for item in corrected_items] == ["review_outcome", "line_changes"]
    assert len(feedback_items(rejected)) == 1


def test_feedback_has_no_reviewer_or_free_text() -> None:
    items = feedback_items(_stored("rejected"))
    rendered = repr(items)
    assert "secret reviewer" not in rendered
    assert "client comment" not in rendered


def test_feedback_ids_are_stable() -> None:
    stored = _stored("approved_unchanged")
    first = feedback_items(stored)
    second = feedback_items(stored)
    assert first[0]["feedback_id"] == second[0]["feedback_id"]


class FakeFeedback:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send(self, **kwargs) -> None:
        self.calls.append(kwargs)


JOB = Job(1, 7, 42, SEND_FEEDBACK, 1)


def _handler_with(monkeypatch: pytest.MonkeyPatch, stored: StoredOutcome | None, sender) -> None:
    monkeypatch.setattr(review_outcomes, "get", lambda conn, tenant_id, email_id: stored)
    make_send_feedback(sender)(None, JOB)


def test_feedback_comment_counts_the_lines() -> None:
    line = LineOutcome(
        line_index=0,
        kind="unchanged",
        proposed_code="PF60375",
        final_code="PF60375",
        proposed_quantity=1,
        final_quantity=1,
        proposed_by="alias",
    )
    assert feedback_items(_stored("approved_unchanged", [line, line]))[0]["comment"] == "0 of 2 lines changed"


def test_handler_sends_every_item_on_the_saved_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeFeedback()
    _handler_with(monkeypatch, _stored("approved_unchanged"), fake)
    assert [(call["key"], call["trace_id"]) for call in fake.calls] == [("review_outcome", TRACE)]


def test_handler_skips_without_a_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    _handler_with(monkeypatch, _stored("approved_unchanged"), None)  # no error: the job is done


def test_handler_skips_without_a_trace(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeFeedback()
    _handler_with(monkeypatch, _stored("approved_unchanged").model_copy(update={"trace_id": None}), fake)
    assert fake.calls == []


def test_handler_raises_when_the_outcome_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(LookupError):
        _handler_with(monkeypatch, None, FakeFeedback())


class RecordingClient:
    def __init__(self, conflict: bool = False) -> None:
        self.conflict = conflict
        self.feedback: list[dict] = []
        self.project_lookups: list[str] = []

    def read_project(self, *, project_name: str):
        self.project_lookups.append(project_name)
        return SimpleNamespace(id=PROJECT)

    def create_feedback(self, **kwargs) -> None:
        if self.conflict:
            raise LangSmithConflictError("already exists")
        self.feedback.append(kwargs)


PROJECT = UUID("87654321-4321-8765-4321-876543218765")


def _send(sender: LangSmithFeedback) -> None:
    sender.send(trace_id=TRACE, key="review_outcome", score=1.0, value="x", comment=None, feedback_id=TRACE)


def _destination(monkeypatch: pytest.MonkeyPatch, project: str | None, address: dict | None) -> None:
    monkeypatch.setattr(feedback, "resolve_destination", lambda: (project, address))


def test_an_existing_feedback_counts_as_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    _destination(monkeypatch, "orderdesk", None)
    _send(LangSmithFeedback(RecordingClient(conflict=True)))


def test_feedback_names_the_trace_project_looked_up_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _destination(monkeypatch, "orderdesk", None)
    client = RecordingClient()
    sender = LangSmithFeedback(client)
    _send(sender)
    _send(sender)
    assert [call["session_id"] for call in client.feedback] == [PROJECT, PROJECT]
    assert client.project_lookups == ["orderdesk"]


def test_feedback_names_the_agent_address_without_a_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    address = {"agent_id": "a", "environment": "local"}
    _destination(monkeypatch, None, address)
    client = RecordingClient()
    _send(LangSmithFeedback(client))
    assert client.feedback[0]["address"] == address and "session_id" not in client.feedback[0]
    assert client.project_lookups == []
