"""An amendment or a cancellation of a DRAFT quotation, in plain code: the model's reading of the email
(OrderChanges) becomes the new version a person reviews. The model gives line numbers and product words; code
checks the numbers, finds the products in the catalogue and takes the prices from the ERP."""

import re

from orderdesk.catalogue.ports import ErpPort, ProductSearch
from orderdesk.catalogue.text import code_key
from orderdesk.checks.order import line_from_values
from orderdesk.domain.catalogue import PastOrderLine, Product
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.orders import ChangeKind, ClientOrder, OrderChanges
from orderdesk.resolve.ladder import MAX_CANDIDATES, MIN_GAP, MIN_SCORE


def line_text(line: PastOrderLine) -> str:
    finish = f" ({line.finish})" if line.finish else ""
    return f"{line.quantity:g} x {line.code} {line.name}{finish}"


def find_product(text: str, search: ProductSearch, replaced: Product | None = None) -> Product | None:
    """The product these words clearly name, or None (a person chooses).
    For a replaced line (replaced = the old product): the new product is another one, so the old code is taken out
    of the words (models copy it from the order) and the old product out of the candidates; and the old product's
    family is preferred: "en noir mat" means the same product in another finish."""
    if replaced is not None:
        text = re.sub(re.escape(replaced.code), " ", text, flags=re.IGNORECASE)
    candidates = sorted(search.search(text, MAX_CANDIDATES * 4), key=lambda c: -c.score)
    if replaced is not None:
        candidates = [c for c in candidates if code_key(c.product.code) != code_key(replaced.code)]
        same_family = [c for c in candidates if c.product.family == replaced.family]
        candidates = same_family or candidates
    if not candidates or candidates[0].score < MIN_SCORE:
        return None
    if len(candidates) > 1 and candidates[0].score - candidates[1].score < MIN_GAP:
        return None
    return candidates[0].product


def _line(index: int, raw_text: str, quantity: float | None, product: Product | None, evidence: str | None):
    return line_from_values(
        line_index=index, raw_text=raw_text, quantity=quantity, unit=None, product=product, evidence=evidence
    )


def current_draft(order: ClientOrder, customer_id: int, erp: ErpPort) -> DraftOrder:
    """The order as it is, with today's ERP prices: what a cancellation proposes to cancel."""
    lines = [
        _line(index, line_text(line), line.quantity, erp.get_product(line.code), None)
        for index, line in enumerate(order.lines)
    ]
    return _draft(order, customer_id, lines)


def _draft(order: ClientOrder, customer_id: int, lines: list[DraftLine]) -> DraftOrder:
    total = round(sum(line.line_total or 0.0 for line in lines), 2)
    return DraftOrder(customer_id=customer_id, po_number=order.client_ref, lines=lines, total=total)


def apply_changes(
    order: ClientOrder,
    changes: OrderChanges,
    customer_id: int,
    erp: ErpPort,
    search: ProductSearch,
) -> tuple[DraftOrder | None, ChangeKind | None, str | None]:
    """(proposed draft, "amend" or "cancel", None), or (None, None, why a person must read the email)."""
    if changes.cancel_whole_order:
        return current_draft(order, customer_id, erp), "cancel", None
    if not changes.changes:
        return None, None, "the model found no change to make"

    count = len(order.lines)
    removed: set[int] = set()
    products: dict[int, Product | None] = {}
    quantities: dict[int, float] = {}
    evidence: dict[int, str] = {}
    added: list[DraftLine] = []
    for change in changes.changes:
        if change.action == "add_line":
            if not change.product_text or change.quantity is None or change.quantity <= 0:
                return None, None, "an added line needs product words and a quantity"
            index = count + len(added)
            product = find_product(change.product_text, search)
            added.append(_line(index, change.product_text, change.quantity, product, change.evidence))
            continue

        if change.line is None or not 1 <= change.line <= count:
            return None, None, f"line {change.line} is not a line of {order.order_id}"
        index = change.line - 1
        if index in removed:
            return None, None, f"line {change.line} is removed and changed at the same time"
        evidence[index] = change.evidence
        if change.action == "remove_line":
            if index in products or index in quantities:
                return None, None, f"line {change.line} is removed and changed at the same time"
            removed.add(index)
        elif change.action == "set_quantity":
            if change.quantity is None or change.quantity <= 0:
                return None, None, f"line {change.line}: a new quantity must be greater than 0"
            quantities[index] = change.quantity
        else:  # replace_product
            if not change.product_text:
                return None, None, f"line {change.line}: a replaced product needs product words"
            products[index] = find_product(change.product_text, search, erp.get_product(order.lines[index].code))
            if change.quantity is not None and change.quantity > 0:
                quantities[index] = change.quantity

    if len(removed) == count and not added:  # every line removed: the client cancels the whole order
        return current_draft(order, customer_id, erp), "cancel", None

    lines: list[DraftLine] = []
    for index, old_line in enumerate(order.lines):
        if index in removed:
            continue
        product = products[index] if index in products else erp.get_product(old_line.code)
        quantity = quantities.get(index, old_line.quantity)
        lines.append(_line(index, line_text(old_line), quantity, product, evidence.get(index)))
    return _draft(order, customer_id, [*lines, *added]), "amend", None
