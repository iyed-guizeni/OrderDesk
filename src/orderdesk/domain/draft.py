"""What Validate produces: the draft order a person reviews (prices from the ERP, warnings, total).

No customer name or address here: the id is enough, the review screen looks the name up.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from orderdesk.domain.catalogue import Product

LineIssue = Literal["no_product", "no_quantity", "no_price", "discontinued", "unit_differs"]
OrderIssueKind = Literal["po_already_used", "possible_duplicate", "unknown_customer", "no_lines"]
WARNING_ONLY: frozenset[str] = frozenset({"possible_duplicate"})  # shown to the reviewer, never blocks approval


class DraftLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    line_index: int
    raw_text: str
    quantity: float | None
    unit: str | None
    product: Product | None
    unit_price: float | None
    line_total: float | None
    issues: list[LineIssue] = []
    evidence: str | None = None
    change: Literal["kept", "changed", "added"] | None = None  # amendments only: the line compared with today


class OrderIssue(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: OrderIssueKind
    detail: str
    order_id: str | None = None  # the other order, for po_already_used and possible_duplicate


class DraftOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    customer_id: int | None
    po_number: str | None
    lines: list[DraftLine]
    order_issues: list[OrderIssue] = []
    total: float

    @property
    def blocking(self) -> list[OrderIssue]:
        """The issues that forbid approval: all but warnings (a possible duplicate is for a person to judge)."""
        return [issue for issue in self.order_issues if issue.kind not in WARNING_ONLY]
