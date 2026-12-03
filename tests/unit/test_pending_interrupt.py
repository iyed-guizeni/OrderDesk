"""pending_interrupt tells the review pause from the reply pause, also for reviews paused before replies existed."""

from types import SimpleNamespace

from orderdesk.services.review import pending_interrupt


def _snapshot(*values) -> SimpleNamespace:
    return SimpleNamespace(tasks=[SimpleNamespace(interrupts=[SimpleNamespace(value=value) for value in values])])


def test_a_review_paused_before_batch_6_is_still_a_review() -> None:
    legacy = {"draft": {"lines": []}, "errors": []}
    assert pending_interrupt(_snapshot(legacy)) == {**legacy, "kind": "review"}


def test_kinded_payloads_are_returned_unchanged() -> None:
    reply = {"kind": "reply", "reply": {}, "errors": []}
    assert pending_interrupt(_snapshot(reply)) == reply
    assert pending_interrupt(SimpleNamespace(tasks=[])) is None
