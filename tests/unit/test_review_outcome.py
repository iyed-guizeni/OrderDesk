import pytest

from orderdesk.checks.review_outcome import review_outcome
from orderdesk.domain.catalogue import Product
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.resolution import LineResolution, ResolvedOrder
from orderdesk.domain.review import ReviewDecision

PRODUCT_A = Product(code="PF60375", name="A", family="Tap", list_price=10)
PRODUCT_B = Product(code="PF60376", name="B", family="Tap", list_price=10)


def _draft_line(index: int, product: Product | None, quantity: float = 2) -> DraftLine:
    return DraftLine(
        line_index=index,
        raw_text="synthetic line",
        quantity=quantity,
        unit="piece",
        product=product,
        unit_price=10,
        line_total=quantity * 10,
    )


def _draft(product: Product | None = PRODUCT_A, quantity: float = 2) -> DraftOrder:
    return DraftOrder(customer_id=1, po_number="PO-1", lines=[_draft_line(0, product, quantity)], total=quantity * 10)


def _approved(product: Product | None = PRODUCT_A, quantity: float = 2) -> DraftOrder:
    return _draft(product, quantity)


def _resolved(method: str = "search") -> ResolvedOrder:
    return ResolvedOrder(
        customer=None,
        lines=[LineResolution(line_index=0, status="resolved", product=PRODUCT_A, method=method, next_step="done")],
    )


@pytest.mark.parametrize(
    ("draft", "approved", "kind"),
    [
        (_draft(), _approved(), "unchanged"),
        (_draft(None), _approved(PRODUCT_A), "filled"),
        (_draft(PRODUCT_A), _approved(PRODUCT_B), "code_changed"),
        (_draft(PRODUCT_A, 2), _approved(PRODUCT_A, 3), "quantity_changed"),
        (_draft(PRODUCT_A, 2), _approved(PRODUCT_B, 3), "code_and_quantity_changed"),
    ],
)
def test_line_change_kinds(draft: DraftOrder, approved: DraftOrder, kind: str) -> None:
    outcome = review_outcome(draft, approved, _resolved(), ReviewDecision(action="approve", reviewer="r"))
    assert outcome.lines[0].kind == kind


def test_removed_is_corrected() -> None:
    outcome = review_outcome(_draft(), None, _resolved(), ReviewDecision(action="approve", reviewer="r"))
    assert outcome.outcome == "corrected"
    assert outcome.lines[0].kind == "removed"


def test_unchanged_and_corrected_and_rejected() -> None:
    unchanged = review_outcome(_draft(), _approved(), _resolved(), ReviewDecision(action="approve", reviewer="r"))
    corrected = review_outcome(
        _draft(),
        _approved(PRODUCT_A, 3),
        _resolved(),
        ReviewDecision(action="approve", reviewer="r"),
    )
    rejected = review_outcome(
        _draft(),
        None,
        _resolved(),
        ReviewDecision(action="reject", reviewer="r", reason="other"),
    )
    assert unchanged.outcome == "approved_unchanged"
    assert corrected.outcome == "corrected"
    assert rejected.outcome == "rejected"
    assert rejected.lines == []


def test_reject_keeps_the_reason() -> None:
    outcome = review_outcome(
        _draft(),
        None,
        _resolved(),
        ReviewDecision(action="reject", reviewer="r", reason="cannot_fulfil"),
    )
    assert outcome.reject_reason == "cannot_fulfil"


def test_code_key_and_resolution_method() -> None:
    draft = _draft(Product(code="PF 60375", name="A", family="Tap", list_price=10))
    approved = _approved(PRODUCT_A)
    outcome = review_outcome(draft, approved, _resolved("llm_choice"), ReviewDecision(action="approve", reviewer="r"))
    assert outcome.lines[0].kind == "unchanged"
    assert outcome.lines[0].proposed_by == "llm_choice"
