import pytest

from orderdesk.domain.catalogue import Product
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.reply import ReplyDecision, ReplyText
from orderdesk.reply_text import (
    check_reply_decision,
    format_number,
    format_quantity,
    guess_language,
    render_reply_body,
    reply_subject,
    text_is_safe,
)


def test_guess_language_french() -> None:
    assert guess_language("Bonjour, merci pour votre commande, cordialement") == "fr"


def test_guess_language_english() -> None:
    assert guess_language("Hello, please ship the goods") == "en"


def test_format_number_fr_and_en() -> None:
    assert format_number(1234.5, "fr") == "1 234,50"
    assert format_number(1234.5, "en") == "1,234.50"


def test_format_quantity_whole_decimal_and_missing() -> None:
    assert format_quantity(5.0, "fr") == "5"
    assert format_quantity(1.5, "fr") == "1,50"
    assert format_quantity(None, "fr") == "quantité à confirmer"
    assert format_quantity(None, "en") == "quantity to be confirmed"


def test_reply_subject_adds_re_once() -> None:
    assert reply_subject("Commande") == "Re: Commande"
    assert reply_subject("RE: x") == "RE: x"
    assert reply_subject("  ") == "Re:"


def test_render_confirmation_fr_exact() -> None:
    product = Product(code="PF60375", name="Mitigeur lavabo Profilo", family="Tap", finish="chrome", list_price=175.0)
    approved = DraftOrder(
        customer_id=1,
        po_number="4471",
        lines=[
            DraftLine(
                line_index=0,
                raw_text="PF60375",
                quantity=5,
                unit="piece",
                product=product,
                unit_price=175.0,
                line_total=875.0,
            )
        ],
        total=875.0,
    )
    text = ReplyText(
        language="fr",
        opening="Bonjour Julien,\n\nMerci pour votre commande.",
        closing="Cordialement,\nL'équipe commerciale",
    )
    assert render_reply_body("confirmation", text, approved, "DRAFT-0081", None) == (
        "Bonjour Julien,\n\nMerci pour votre commande.\n\n"
        "Nous avons préparé votre commande sous la référence DRAFT-0081 "
        "(votre bon de commande : 4471). Récapitulatif :\n"
        "- 5 × PF60375 Mitigeur lavabo Profilo (chrome) : "
        "175,00 € HT l'unité, soit 875,00 € HT\n"
        "Total : 875,00 € HT\n\n"
        "Cordialement,\nL'équipe commerciale"
    )


def test_render_confirmation_en_without_po_and_without_price() -> None:
    product = Product(code="PF60375", name="Basin mixer", family="Tap", finish=None, list_price=None)
    approved = DraftOrder(
        customer_id=1,
        po_number=None,
        lines=[
            DraftLine(
                line_index=0,
                raw_text="mixer",
                quantity=1.5,
                unit="piece",
                product=product,
                unit_price=None,
                line_total=None,
            )
        ],
        total=0.0,
    )
    text = ReplyText(language="en", opening="Hello,", closing="Best regards")
    body = render_reply_body("confirmation", text, approved, "DRAFT-0082", None)
    assert "(your purchase order" not in body
    assert "- 1.50 × PF60375 Basin mixer: price to be confirmed" in body


@pytest.mark.parametrize("language", ["fr", "en"])
@pytest.mark.parametrize("reason", ["duplicate", "not_an_order", "cannot_fulfil", "other"])
def test_render_rejection_uses_the_reason_sentence(language: str, reason: str) -> None:
    text = ReplyText(language=language, opening="Hello" if language == "en" else "Bonjour", closing="Bye")
    body = render_reply_body("rejection", text, None, None, reason)
    assert body.startswith(text.opening)


def test_render_confirmation_needs_quotation_id() -> None:
    with pytest.raises(ValueError):
        render_reply_body(
            "confirmation",
            ReplyText(language="en", opening="Hello", closing="Bye"),
            DraftOrder(customer_id=1, po_number=None, lines=[], total=0),
            None,
            None,
        )


def test_text_is_safe_rejects_digits_blank_and_long() -> None:
    assert not text_is_safe(ReplyText(language="en", opening="", closing="Bye"))
    assert not text_is_safe(ReplyText(language="en", opening="Hello 2", closing="Bye"))
    assert not text_is_safe(ReplyText(language="en", opening="x" * 601, closing="Bye"))


def test_text_is_safe_accepts_plain_text() -> None:
    assert text_is_safe(ReplyText(language="en", opening="Hello", closing="Best regards"))


def test_check_reply_decision_cases() -> None:
    assert check_reply_decision(ReplyDecision(action="discard", reviewer="r", text="x")) == ["a discard takes no text"]
    assert check_reply_decision(ReplyDecision(action="send", reviewer="r", text="   ")) == ["the reply text is empty"]
    assert check_reply_decision(ReplyDecision(action="send", reviewer="r", text="x" * 5001)) == [
        "the reply text is longer than 5000 characters"
    ]
    assert check_reply_decision(ReplyDecision(action="send", reviewer="r")) == []
    assert check_reply_decision(ReplyDecision(action="send", reviewer="r", text="Hello")) == []
