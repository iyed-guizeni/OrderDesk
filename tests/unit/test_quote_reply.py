"""The reply to a request for prices: every number and code comes from Validate, never from the model."""

import pytest

from orderdesk.domain.catalogue import Product
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.handoff import Handoff
from orderdesk.reply_text import render_reply_body, template_text
from orderdesk.workflow.reply import reply_kind
from orderdesk.workflow.state import WorkflowState
from tests.factories import make_email

MIXER = Product(code="FA21011", name="Mitigeur lavabo Arvea", family="Arvea", finish="noir mat", list_price=159)
OLD = Product(code="FA10000", name="Mitigeur Ancien", family="Ancien", active=False, list_price=99)


def line(index: int, product: Product | None, quantity: float | None, issues=()) -> DraftLine:
    price = product.list_price if product is not None else None
    total = price * quantity if price is not None and quantity is not None else None
    return DraftLine(
        line_index=index,
        raw_text=f"line {index} as the client wrote it",
        quantity=quantity,
        unit=None,
        product=product,
        unit_price=price,
        line_total=total,
        issues=list(issues),
    )


def quote(*lines: DraftLine) -> DraftOrder:
    return DraftOrder(
        customer_id=1, po_number=None, lines=list(lines), total=sum(item.line_total or 0 for item in lines)
    )


def test_priced_lines_and_the_total_are_listed_with_the_terms() -> None:
    body = render_reply_body("quote", template_text("fr"), None, None, None, quote=quote(line(0, MIXER, 2)))

    assert "- 2 × FA21011 Mitigeur lavabo Arvea (noir mat) : 159,00 € HT l'unité, soit 318,00 € HT" in body
    assert "Total : 318,00 € HT" in body
    assert "sous réserve de disponibilité" in body


def test_a_price_without_quantity_is_given_per_unit() -> None:
    body = render_reply_body("quote", template_text("en"), None, None, None, quote=quote(line(0, MIXER, None)))

    assert "- FA21011 Mitigeur lavabo Arvea (noir mat): 159.00 € excl. VAT each" in body
    assert "Total" not in body


def test_unknown_and_discontinued_products_are_never_priced() -> None:
    draft = quote(line(0, None, 3, ["no_product"]), line(1, OLD, 1, ["discontinued"]))
    body = render_reply_body("quote", template_text("en"), None, None, None, quote=draft)

    assert '- "line 0 as the client wrote it": we will get back to you on this item' in body
    assert "- 1 × FA10000 Mitigeur Ancien: this product is no longer available" in body
    assert "99" not in body


def test_a_request_with_no_line_gets_a_holding_answer() -> None:
    body = render_reply_body("quote", template_text("fr"), None, None, None, quote=quote())

    assert "revenons vers vous rapidement avec une offre" in body


def classified(label: str, confidence: str = "high") -> EmailClassification:
    return EmailClassification(evidence="prix", label=label, confidence=confidence)


@pytest.mark.parametrize(
    ("changes", "kind"),
    [
        ({"classification": classified("quote_request"), "draft_order": quote()}, "quote"),
        (
            {
                "classification": classified("other"),
                "handoff": Handoff(label="other", team="sales", priority="normal", summary=None, written_by="code"),
            },
            "acknowledgement",
        ),
    ],
)
def test_the_reply_kind_follows_the_branch(changes: dict, kind: str) -> None:
    assert reply_kind(WorkflowState(email=make_email(), **changes)) == (kind, None)


def test_an_uncertain_request_for_prices_is_not_quoted() -> None:
    state = WorkflowState(email=make_email(), classification=classified("quote_request", "low"), draft_order=quote())
    with pytest.raises(ValueError):
        reply_kind(state)
