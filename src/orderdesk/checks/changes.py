"""An amendment or a cancellation of a DRAFT quotation, in plain code: the model's reading of the email
(OrderChanges) becomes the new version of the order, as order lines in the same shape Extract gives for a new
order. The same Resolve ladder then finds each product (code, then the LLM choice, then the Resolver agent), and
Validate prices it from the ERP. A cancellation needs none of that: the order as it is today is what gets cancelled.

The model gives line numbers and product words; code checks the numbers and builds the lines:
- a kept line, or a line with only a new quantity: its product is the code already on the order;
- a replaced product: the model's words, with the old code taken out (models copy it from <order>); code first
  tries to find the new product itself (the old product left out, its family preferred), else the ladder decides;
- an added line: the model's words, or "same as usual" words that send it to the Resolver agent's past orders.
"""

import re
from dataclasses import dataclass, field

from orderdesk.catalogue.ports import ErpPort, ProductSearch
from orderdesk.catalogue.text import code_key
from orderdesk.checks.order import line_from_values
from orderdesk.domain.catalogue import PastOrderLine, Product
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.domain.orders import ChangeKind, ClientOrder, LineMark, OrderChanges
from orderdesk.resolve.ladder import MAX_CANDIDATES, MIN_GAP, MIN_SCORE


def line_text(line: PastOrderLine) -> str:
    finish = f" ({line.finish})" if line.finish else ""
    return f"{line.quantity:g} x {line.code} {line.name}{finish}"


def without_code(text: str, code: str) -> str:
    return " ".join(re.sub(re.escape(code), " ", text, flags=re.IGNORECASE).split())


def find_product(text: str, search: ProductSearch, replaced: Product | None = None) -> Product | None:
    """The product these words clearly name, or None (the ladder goes on).
    For a replaced line (replaced = the old product): the new product is another one, so the old code is taken out
    of the words and the old product out of the candidates; and the old product's family is preferred:
    "en noir mat" means the same product in another finish."""
    if replaced is not None:
        text = without_code(text, replaced.code)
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


@dataclass(frozen=True)
class ReadChanges:
    """The outcome: a cancellation, an amendment (new lines for the ladder), or a problem for a person."""

    kind: ChangeKind | None
    lines: ExtractedOrder | None = None  # amend: the whole new version, in Extract's shape
    marks: list[LineMark] = field(default_factory=list)  # amend: kept / changed / added, per line
    problem: str | None = None


def _refused(problem: str) -> ReadChanges:
    return ReadChanges(kind=None, problem=problem)


def _on_order(raw_text: str, quantity: float, code: str) -> ExtractedLine:
    """A line whose product is the one already on the order. code_as_written holds the ORDER's code here (not the
    client's words): the ladder's exact-code step finds it, with no alias or search."""
    return ExtractedLine(raw_text=raw_text, quantity=quantity, product=ProductInfo(kind="named", code_as_written=code))


def read_changes(order: ClientOrder, changes: OrderChanges, erp: ErpPort, search: ProductSearch) -> ReadChanges:
    if changes.cancel_whole_order:
        return ReadChanges(kind="cancel")
    if not changes.changes:
        return _refused("the model found no change to make")

    count = len(order.lines)
    removed: set[int] = set()
    quantities: dict[int, float] = {}
    replaced: dict[int, ExtractedLine] = {}
    evidence: dict[int, str] = {}
    added: list[ExtractedLine] = []
    for change in changes.changes:
        if change.action == "add_line":
            if change.quantity is None or change.quantity <= 0:
                return _refused("an added line needs a quantity")
            if change.reference_text:  # "les mêmes cartouches que d'habitude": the answer is in past orders
                product = ProductInfo(
                    kind="previous_order", text=change.product_text, reference_text=change.reference_text
                )
            elif change.product_text:
                product = ProductInfo(kind="named", text=change.product_text)
            else:
                return _refused("an added line needs product words")
            added.append(ExtractedLine(raw_text=change.evidence, quantity=change.quantity, product=product))
            continue

        if change.line is None or not 1 <= change.line <= count:
            return _refused(f"line {change.line} is not a line of {order.order_id}")
        index = change.line - 1
        if index in removed or (change.action == "remove_line" and (index in quantities or index in replaced)):
            return _refused(f"line {change.line} is removed and changed at the same time")
        evidence[index] = change.evidence
        if change.action == "remove_line":
            removed.add(index)
        elif change.action == "set_quantity":
            if change.quantity is None or change.quantity <= 0:
                return _refused(f"line {change.line}: a new quantity must be greater than 0")
            quantities[index] = change.quantity
        else:  # replace_product
            if not change.product_text:
                return _refused(f"line {change.line}: a replaced product needs product words")
            old_code = order.lines[index].code
            words = without_code(change.product_text, old_code)
            found = find_product(words, search, erp.get_product(old_code))
            product = (
                ProductInfo(kind="named", code_as_written=found.code)  # code found it: the ladder takes the code
                if found is not None
                else ProductInfo(kind="named", text=words or None)  # the ladder searches, then the LLM, the agent
            )
            replaced[index] = ExtractedLine(raw_text=change.evidence, quantity=1.0, product=product)
            if change.quantity is not None and change.quantity > 0:
                quantities[index] = change.quantity

    if len(removed) == count and not added:  # every line removed: the client cancels the whole order
        return ReadChanges(kind="cancel")

    lines: list[ExtractedLine] = []
    marks: list[LineMark] = []
    for index, old in enumerate(order.lines):
        if index in removed:
            continue
        quantity = quantities.get(index, old.quantity)
        if index in replaced:
            lines.append(replaced[index].model_copy(update={"quantity": quantity}))
        elif index in quantities:
            lines.append(_on_order(evidence[index], quantity, old.code))
        else:
            lines.append(_on_order(line_text(old), quantity, old.code))
        marks.append("changed" if index in evidence else "kept")
    lines.extend(added)
    marks.extend(["added"] * len(added))
    return ReadChanges(kind="amend", lines=ExtractedOrder(po_number=order.client_ref, lines=lines), marks=marks)


def _line(index: int, raw_text: str, quantity: float | None, product: Product | None) -> DraftLine:
    return line_from_values(
        line_index=index, raw_text=raw_text, quantity=quantity, unit=None, product=product, evidence=None
    )


def current_draft(order: ClientOrder, customer_id: int, erp: ErpPort) -> DraftOrder:
    """The order as it is, with today's ERP prices: what a cancellation proposes to cancel."""
    lines = [
        _line(index, line_text(line), line.quantity, erp.get_product(line.code))
        for index, line in enumerate(order.lines)
    ]
    total = round(sum(line.line_total or 0.0 for line in lines), 2)
    return DraftOrder(customer_id=customer_id, po_number=order.client_ref, lines=lines, total=total)
