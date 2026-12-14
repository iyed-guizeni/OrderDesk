from orderdesk.domain.draft import DraftLine, DraftOrder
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
TEAM_SENTENCES: dict[str, dict[str, str]] = {
    "fr": {
        "sales": "Votre message a été transmis à notre service commercial, qui revient vers vous rapidement.",
        "after_sales": "Votre message a été transmis à notre service après-vente, qui revient vers vous rapidement.",
        "accounting": "Votre message a été transmis à notre service comptabilité, qui revient vers vous rapidement.",
        "logistics": "Votre message a été transmis à notre service logistique, qui revient vers vous rapidement.",
        "none": "Nous avons bien reçu votre message.",
    },
    "en": {
        "sales": "Your message has been passed on to our sales team, who will get back to you shortly.",
        "after_sales": "Your message has been passed on to our after-sales team, who will get back to you shortly.",
        "accounting": "Your message has been passed on to our accounts team, who will get back to you shortly.",
        "logistics": "Your message has been passed on to our logistics team, who will get back to you shortly.",
        "none": "We have received your message.",
    },
}
QUOTE_TEXT: dict[str, dict[str, str]] = {
    "fr": {
        "intro": "Voici nos prix pour votre demande :",
        "nothing": "Nous avons bien reçu votre demande de prix et revenons vers vous rapidement avec une offre.",
        "unavailable": "ce produit n'est plus disponible",
        "unknown": "nous revenons vers vous sur ce point",
        "terms": "Prix hors TVA, valables à la date de ce message et sous réserve de disponibilité à la commande.",
    },
    "en": {
        "intro": "Here are our prices for your request:",
        "nothing": "We have received your request for prices and will get back to you shortly with an offer.",
        "unavailable": "this product is no longer available",
        "unknown": "we will get back to you on this item",
        "terms": "Prices excl. VAT, valid on the date of this message and subject to availability when you order.",
    },
}
CHANGE_REFUSED: dict[str, dict[str, str]] = {
    "fr": {
        "amend": "Nous ne pouvons pas appliquer la modification demandée : votre commande {id} reste inchangée. "
        "Nous revenons vers vous rapidement.",
        "cancel": "Nous ne pouvons pas annuler votre commande {id} en l'état : elle reste enregistrée. "
        "Nous revenons vers vous rapidement.",
    },
    "en": {
        "amend": "We cannot apply the requested change: your order {id} stays as it was. "
        "We will get back to you shortly.",
        "cancel": "We cannot cancel your order {id} as it stands: it remains in place. "
        "We will get back to you shortly.",
    },
}
MAX_QUOTED_WORDING_CHARS = 120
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


def _price_detail(line: DraftLine, language: Language) -> str:
    if line.unit_price is None:
        return "prix à confirmer" if language == "fr" else "price to be confirmed"
    unit = format_number(line.unit_price, language)
    if line.quantity is None or line.line_total is None:
        return f"{unit} € HT l'unité" if language == "fr" else f"{unit} € excl. VAT each"
    line_total = format_number(line.line_total, language)
    if language == "fr":
        return f"{unit} € HT l'unité, soit {line_total} € HT"
    return f"{unit} € excl. VAT each, {line_total} € excl. VAT"


def _product_line(line: DraftLine, detail: str, language: Language) -> str:
    product = line.product
    if product is None:
        raise ValueError("a product line needs a product")
    finish = f" ({product.finish})" if product.finish else ""
    quantity = f"{format_quantity(line.quantity, language)} × " if line.quantity is not None else ""
    separator = " : " if language == "fr" else ": "
    return f"- {quantity}{product.code} {product.name}{finish}{separator}{detail}"


def _total(total: float, language: Language) -> str:
    if language == "fr":
        return f"Total : {format_number(total, 'fr')} € HT"
    return f"Total: {format_number(total, 'en')} € excl. VAT"


CHANGE_INTRO: dict[str, dict[str, str]] = {
    "fr": {
        "confirmation": "Nous avons préparé votre commande sous la référence {id}{po}. Récapitulatif :",
        "amended": "Nous avons modifié votre commande {id}{po} comme demandé. Nouveau récapitulatif :",
        "cancelled": "Nous avons annulé votre commande {id}{po} comme demandé.",
    },
    "en": {
        "confirmation": "We have prepared your order under reference {id}{po}. Summary:",
        "amended": "We have changed your order {id}{po} as requested. New summary:",
        "cancelled": "We have cancelled your order {id}{po} as requested.",
    },
}


def _confirmation_middle(
    approved: DraftOrder | None, quotation_id: str | None, language: Language, kind: str = "confirmation"
) -> list[str]:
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
    intro = CHANGE_INTRO[language][kind].format(id=quotation_id, po=po)
    if kind == "cancelled":
        return [intro]
    lines = [_product_line(line, _price_detail(line, language), language) for line in approved.lines]
    return [intro, *lines, _total(approved.total, language)]


def _quote_middle(quote: DraftOrder | None, language: Language) -> list[str]:
    """Prices come from the ERP through Validate: the model never writes a number."""
    if quote is None:
        raise ValueError("a quote reply needs the validated lines")
    words = QUOTE_TEXT[language]
    if not quote.lines:
        return [words["nothing"]]
    rendered: list[str] = []
    priced_total = 0.0
    priced = False
    for line in quote.lines:
        if line.product is None:
            wording = " ".join(line.raw_text.split())[:MAX_QUOTED_WORDING_CHARS]
            quoted = f"« {wording} »" if language == "fr" else f'"{wording}"'
            separator = " : " if language == "fr" else ": "
            rendered.append(f"- {quoted}{separator}{words['unknown']}")
        elif "discontinued" in line.issues:
            rendered.append(_product_line(line, words["unavailable"], language))
        else:
            rendered.append(_product_line(line, _price_detail(line, language), language))
            if line.line_total is not None:
                priced_total += line.line_total
                priced = True
    # only what is quoted counts: never Validate's order total, which may include unavailable lines
    total = [_total(round(priced_total, 2), language)] if priced else []
    return [words["intro"], *rendered, *total, "", words["terms"]]


def render_reply_body(
    kind: ReplyKind,
    text: ReplyText,
    approved: DraftOrder | None,
    quotation_id: str | None,
    reason: str | None,
    *,
    quote: DraftOrder | None = None,
    team: str | None = None,
    change: str | None = None,
) -> str:
    """The LLM's opening and closing around facts written by code (codes, prices, references, reasons)."""
    language = text.language
    if kind in {"confirmation", "amended", "cancelled"}:
        middle = _confirmation_middle(approved, quotation_id, language, kind)
    elif kind == "quote":
        middle = _quote_middle(quote, language)
    elif kind == "change_refused":
        if change is None or quotation_id is None:
            raise ValueError("a refused change needs the change kind and the order id")
        middle = [CHANGE_REFUSED[language][change].format(id=quotation_id)]
    elif kind == "acknowledgement":
        if team is None:
            raise ValueError("an acknowledgement needs the team that takes over")
        middle = [TEAM_SENTENCES[language][team]]
    else:
        if reason is None:
            raise ValueError("rejection reply needs a reason")
        middle = [REASON_SENTENCES[language][reason]]
    return "\n".join([text.opening, "", *middle, "", text.closing])


def check_reply_decision(decision: ReplyDecision) -> list[str]:
    if decision.action == "discard" and decision.text is not None:
        return ["a discard takes no text"]
    if decision.action == "send" and decision.text is not None and not decision.text.strip():
        return ["the reply text is empty"]
    if decision.action == "send" and decision.text is not None and len(decision.text) > MAX_REPLY_CHARS:
        return [f"the reply text is longer than {MAX_REPLY_CHARS} characters"]
    return []
