"""A person's answer at the Review pause. "Edit" is an approve with changes. Code checks it (checks/order.py)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from orderdesk.domain.persona import Role

RejectReason = Literal["duplicate", "not_an_order", "cannot_fulfil", "other"]

NOTIFY_BY_DEFAULT: dict[str, bool] = {
    "duplicate": False,
    "not_an_order": False,
    "cannot_fulfil": True,
    "other": False,
}


class LineChange(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    line_index: int
    code: str | None = None
    quantity: float | None = None
    remove: bool = False


class ReviewDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["approve", "reject", "submit"]  # submit: save the changes and ask someone else to approve
    reviewer: str = Field(min_length=1)
    changes: list[LineChange] = []
    comment: str | None = None
    reason: RejectReason | None = None
    notify_client: bool | None = None
    role: Role | None = None  # None: an operator tool (the CLI)
    approval_limit: float | None = None  # the largest total this reviewer may approve; None: no limit

    @model_validator(mode="after")
    def _reject_fields(self) -> "ReviewDecision":
        if self.action != "reject" and (self.reason is not None or self.notify_client is not None):
            raise ValueError(f"only a reject takes a reason or notify_client, not {self.action}")
        if self.action == "reject" and self.reason is None:
            raise ValueError("a reject needs a reason: duplicate, not_an_order, cannot_fulfil or other")
        return self

    @property
    def notifies_client(self) -> bool:
        """True only for a reject whose client must get a refusal email."""
        if self.action != "reject" or self.reason is None:
            return False
        return self.notify_client if self.notify_client is not None else NOTIFY_BY_DEFAULT[self.reason]
