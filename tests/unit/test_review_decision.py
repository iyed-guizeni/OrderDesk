import pytest

from orderdesk.domain.review import NOTIFY_BY_DEFAULT, ReviewDecision


def test_reject_needs_a_reason() -> None:
    with pytest.raises(ValueError):
        ReviewDecision(action="reject", reviewer="r")


def test_approve_takes_no_reason_or_notify() -> None:
    with pytest.raises(ValueError):
        ReviewDecision(action="approve", reviewer="r", reason="other")
    with pytest.raises(ValueError):
        ReviewDecision(action="approve", reviewer="r", notify_client=True)


@pytest.mark.parametrize(
    ("reason", "notify"),
    [("duplicate", False), ("not_an_order", False), ("cannot_fulfil", True), ("other", False)],
)
def test_notify_default_by_reason(reason: str, notify: bool) -> None:
    decision = ReviewDecision(action="reject", reviewer="r", reason=reason)
    assert decision.notifies_client is notify
    assert NOTIFY_BY_DEFAULT[reason] is notify


def test_explicit_notify_overrides_the_default() -> None:
    decision = ReviewDecision(action="reject", reviewer="r", reason="duplicate", notify_client=True)
    assert decision.notifies_client is True


def test_approve_never_notifies() -> None:
    assert ReviewDecision(action="approve", reviewer="r").notifies_client is False
