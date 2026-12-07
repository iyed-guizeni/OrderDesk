from typing import Literal

from pydantic import BaseModel, ConfigDict

from orderdesk.domain.resolution import Method
from orderdesk.domain.review import RejectReason

LineChangeKind = Literal[
    "unchanged",
    "filled",
    "code_changed",
    "quantity_changed",
    "code_and_quantity_changed",
    "removed",
]


class LineOutcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    line_index: int
    kind: LineChangeKind
    proposed_code: str | None
    final_code: str | None
    proposed_quantity: float | None
    final_quantity: float | None
    proposed_by: Method | None


class ReviewOutcome(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    outcome: Literal["approved_unchanged", "corrected", "rejected"]
    po_number: str | None
    lines: list[LineOutcome]
    reject_reason: RejectReason | None = None
