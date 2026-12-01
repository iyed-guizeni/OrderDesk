from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.reply import MAX_REPLY_CHARS, Language, ReplyDecision, ReplyKind, ReplyText

FRENCH_MARKERS = ("bonjour", "merci", "commande", "cordialement", " le ", " la ", " les ", " des ", " pour ")
TEMPLATE_TEXT: dict[str, tuple[str, str]] = {
    "fr": ("Bonjour,\n\nMerci pour votre message.", "Cordialement,\nLe service commercial"),
    "en": ("Hello,\n\nThank you for your message.", "Best regards,\nThe sales team"),
}
REASON_SENTENCES: dict[str, dict[str, str]] = {
    "fr": {
        "duplicate": "Nous avons déjà reçu cette commande et elle est en cours de traitement : "
                      "nous n'enregistrons donc pas ce second envoi.",
        "not_an_order": "Votre message ne contient pas de commande que nous puissions enregistrer.",
        "cannot_fulfil": "Nous ne sommes malheureusement pas en mesure de donner suite à cette commande en l'état. "
                         "Nous revenons vers vous rapidement.",
        "other": "Nous ne pouvons pas donner suite à cette commande en l'état. Nous revenons vers vous rapidement.",
    },
    "en": {
        "duplicate": "We have already received this order and it is being processed, "
                     "so we have not recorded this second copy.",
        "not_an_order": "Your message does not contain an order we can record.",
        "cannot_fulfil": "Unfortunately, we cannot process this order as it stands. We will get back to you shortly.",
        "other": "We cannot process this order as it stands. We will get back to you shortly.",
    },
}
MAX_OPENING_CHARS = 600
MAX_CLOSING_CHARS = 300


def guess_language(text: str) -> Language:
    lowered = f" {text.lower()} "
    return "fr" if sum(marker in lowered for marker in FRENCH_MARKERS) >= 2 else "en"


def template_text(language: Language) -> ReplyText:
    opening, closing = TEMPLATE_TEXT[language]
    return ReplyText(language=language, opening=opening, closing=closing)


def text_is_safe(text: ReplyText) -> bool:
    if not text.opening.strip() or not text.closing.strip():
        return False
    if any(character.isdigit() for character in text.opening + text.closing):
        return False
    return len(text.opening) <= MAX_OPENING_CHARS and len(text.closing) <= MAX_CLOSING_CHARS


def format_number(value: float, language: Language) -> str:
    text = f"{value:,.2f}"
    if language == "fr":
        text = text.replace(",", "__comma__").replace(".", ",").replace("__comma__", " ")
    return text


def format_quantity(value: float | None, language: Language) -> str:
    if value is None:
        return "quantité à confirmer" if language == "fr" else "quantity to be confirmed"
    if value.is_integer():
        return str(int(value))
    return format_number(value, language)


def reply_subject(subject: str) -> str:
    stripped = subject.strip()
    if stripped.lower().startswith("re:"):
        return stripped
    if not stripped:
        return "Re:"
    return f"Re: {stripped}"


def render_reply_body(
    kind: ReplyKind,
    text: ReplyText,
    approved: DraftOrder | None,
    quotation_id: str | None,
    reason: str | None,
) -> str:
    language = text.language
    if kind == "confirmation":
        if approved is None or quotation_id is None:
            raise ValueError("confirmation reply needs an approved order and quotation id")
        for line in approved.lines:
            if line.product is None:
                raise ValueError("every approved line needs a product")

        po = ""
        if approved.po_number:
            po = (
                f" (votre bon de commande : {approved.po_number})"
                if language == "fr"
                else f" (your purchase order: {approved.po_number})"
            )
        if language == "fr":
            intro = f"Nous avons préparé votre commande sous la référence {quotation_id}{po}. Récapitulatif :"
        else:
            intro = f"We have prepared your order under reference {quotation_id}{po}. Summary:"

        rendered_lines: list[str] = []
        for line in approved.lines:
            product = line.product
            if product is None:
                raise ValueError("every approved line needs a product")
            qty = format_quantity(line.quantity, language)
            finish = f" ({product.finish})" if product.finish else ""
            if language == "fr":
                if line.unit_price is None:
                    detail = "prix à confirmer"
                else:
                    unit = format_number(line.unit_price, "fr")
                    line_total = format_number(line.line_total or 0.0, "fr")
                    detail = f"{unit} € HT l'unité, soit {line_total} € HT"
                rendered_lines.append(f"- {qty} × {product.code} {product.name}{finish} : {detail}")
            else:
                if line.unit_price is None:
                    detail = "price to be confirmed"
                else:
                    unit = format_number(line.unit_price, "en")
                    line_total = format_number(line.line_total or 0.0, "en")
                    detail = f"{unit} € excl. VAT each, {line_total} € excl. VAT"
                rendered_lines.append(f"- {qty} × {product.code} {product.name}{finish}: {detail}")

        if language == "fr":
            total = f"Total : {format_number(approved.total, 'fr')} € HT"
        else:
            total = f"Total: {format_number(approved.total, 'en')} € excl. VAT"
        body_lines = [text.opening, "", intro, *rendered_lines, total, "", text.closing]
        return "\n".join(body_lines)

    if reason is None:
        raise ValueError("rejection reply needs a reason")
    return f"{text.opening}\n\n{REASON_SENTENCES[language][reason]}\n\n{text.closing}"


def check_reply_decision(decision: ReplyDecision) -> list[str]:
    if decision.action == "discard" and decision.text is not None:
        return ["a discard takes no text"]
    if decision.action == "send" and decision.text is not None and not decision.text.strip():
        return ["the reply text is empty"]
    if decision.action == "send" and decision.text is not None and len(decision.text) > MAX_REPLY_CHARS:
        return [f"the reply text is longer than {MAX_REPLY_CHARS} characters"]
    return []
