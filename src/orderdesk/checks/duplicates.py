"""Is this new order one the client already sent? (business dedupe, ADR 7: flag, never drop)

Intake only drops the SAME email delivered twice (same Message-ID). A client who sends the same order in a new
email is a new email: this check compares the order with the client's orders and drafts.

- Same PO number as an order or draft quotation that is not cancelled → po_already_used, which BLOCKS approval
  (a PO is the client's own unique number: the same PO twice is a duplicate).
- No PO, but exactly the same products and quantities as an order of the last DUPLICATE_WINDOW_DAYS days →
  possible_duplicate, a WARNING only (a client can really order the same thing twice: a person decides).

It runs twice (see workflow/validate.py and workflow/write_draft.py): at Validate, so the reviewer sees it early,
and again right before the ERP write, under a per-client lock, to catch an order written while this one waited.
"""

import datetime
from collections import Counter

from orderdesk.catalogue.ports import ErpPort, OrderBook
from orderdesk.catalogue.text import code_key
from orderdesk.domain.draft import DraftOrder, OrderIssue
from orderdesk.domain.orders import ClientOrder

DUPLICATE_WINDOW_DAYS = 2
RECENT_ORDERS = 50  # the client's latest orders and drafts compared; older confirmed POs: find_order_by_client_ref


def po_issue(po_number: str, order_id: str) -> OrderIssue:
    return OrderIssue(kind="po_already_used", detail=f"PO {po_number} is already on {order_id}", order_id=order_id)


def _signature(lines: list[tuple[str, float]]) -> Counter:
    return Counter((code_key(code), round(quantity, 3)) for code, quantity in lines)


def draft_lines(draft: DraftOrder) -> list[tuple[str, float]] | None:
    """(code, quantity) of every line; None when a line has no product or quantity yet (nothing to compare)."""
    pairs: list[tuple[str, float]] = []
    for line in draft.lines:
        if line.product is None or line.quantity is None:
            return None
        pairs.append((line.product.code, line.quantity))
    return pairs or None


def find_duplicates(
    po_number: str | None,
    lines: list[tuple[str, float]] | None,
    orders: list[ClientOrder],
    today: datetime.date,
    ignore: frozenset[str] = frozenset(),
) -> list[OrderIssue]:
    """The rule itself, on the client's orders (pure: no ERP call). `ignore`: order ids that are this order."""
    active = [order for order in orders if order.state != "cancelled" and order.order_id not in ignore]
    if po_number:
        wanted = code_key(po_number)
        for order in active:
            if order.client_ref and code_key(order.client_ref) == wanted:
                return [po_issue(po_number, order.order_id)]
        return []
    if not lines:
        return []
    wanted_lines = _signature(lines)
    for order in active:
        age = (today - order.date).days
        if age > DUPLICATE_WINDOW_DAYS:
            continue
        if _signature([(line.code, line.quantity) for line in order.lines]) == wanted_lines:
            when = "today" if age <= 0 else ("yesterday" if age == 1 else f"{age} days ago")
            return [
                OrderIssue(
                    kind="possible_duplicate",
                    detail=(
                        f"Possible duplicate of {order.order_id} ({when}): same products and quantities, "
                        "and no PO number to tell them apart"
                    ),
                    order_id=order.order_id,
                )
            ]
    return []


def order_duplicates(
    draft: DraftOrder,
    orders: OrderBook,
    erp: ErpPort,
    today: datetime.date,
    ignore: frozenset[str] = frozenset(),
) -> list[OrderIssue]:
    """The duplicates of a new order's draft among the client's orders and drafts (reads the ERP)."""
    if draft.customer_id is None:
        return []
    recent = orders.client_orders(draft.customer_id, RECENT_ORDERS)
    issues = find_duplicates(draft.po_number, draft_lines(draft), recent, today, ignore)
    if not issues and draft.po_number:  # an older confirmed order, beyond the recent ones
        older = erp.find_order_by_client_ref(draft.customer_id, draft.po_number)
        if older is not None and older.order_id not in ignore:
            issues = [po_issue(draft.po_number, older.order_id)]
    return issues
