"""Which order an amendment or a cancellation is about, in plain code: references first, then the agent's answer
checked. "AI interprets, code verifies": the Linker agent's order is used only if code finds it is this client's
and its evidence names it."""

import re

from orderdesk.catalogue.ports import OrderBook
from orderdesk.catalogue.text import code_key
from orderdesk.domain.catalogue import Customer
from orderdesk.domain.orders import NO_ORDER, ClientOrder, LinkProposal

MIN_REFERENCE_CHARS = 4  # shorter keys ("12", "PO") would match quantities and words by chance


def reference_keys(text: str) -> set[str]:
    """Every word and every pair of neighbouring words, as code keys: "PO 5581" gives PO5581 and 5581;
    "DRAFT-0003" gives DRAFT0003; "DUR-1203" gives DUR1203."""
    words = re.findall(r"[A-Za-z0-9]+", text)
    keys = {word.upper() for word in words}
    keys |= {(first + second).upper() for first, second in zip(words, words[1:], strict=False)}
    return {key for key in keys if len(key) >= MIN_REFERENCE_CHARS}


def orders_named_in(text: str, orders: list[ClientOrder]) -> list[ClientOrder]:
    """The orders whose id or client PO number the text contains."""
    keys = reference_keys(text)
    return [
        order
        for order in orders
        if code_key(order.order_id) in keys or (order.client_ref and code_key(order.client_ref) in keys)
    ]


def check_link_proposal(
    proposal: LinkProposal, customer: Customer, book: OrderBook
) -> tuple[ClientOrder | None, str | None]:
    """(the verified order, None) if the answer holds; (None, why it was rejected) otherwise."""
    order_id = proposal.order_id.strip()
    if order_id.upper() == NO_ORDER:
        return None, "the agent found no order that clearly fits"
    order = book.get_client_order(customer.id, order_id)
    if order is None:
        return None, f"{order_id!r} is not an order of this client"
    if code_key(order.order_id) not in reference_keys(proposal.evidence):
        return None, f"the evidence does not cite {order.order_id}"
    return order, None
