"""Request bodies. Everything a visitor sends is checked here first; the workflow checks it again (checks/order.py)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from orderdesk.domain.reply import MAX_REPLY_CHARS
from orderdesk.domain.review import RejectReason

MAX_SUBJECT_CHARS = 200
MAX_EMAIL_BODY_CHARS = 5_000
MAX_COMMENT_CHARS = 1_000
MAX_CODE_CHARS = 64
MAX_LINE_CHANGES = 100

PersonaKey = Literal["lea", "marc"]  # the keys of profiles/personas.py DEMO_PERSONAS


class CreateSandboxIn(BaseModel):
    """captcha: the Turnstile widget's one-time token (ignored while the captcha is off, in local development)."""

    model_config = ConfigDict(extra="forbid")

    captcha: str | None = Field(default=None, max_length=2048)


class SendEmailIn(BaseModel):
    """Either a prepared sample (`sample`) or a free-text email written by the visitor, playing a client."""

    model_config = ConfigDict(extra="forbid")

    sample: str | None = Field(default=None, max_length=64)
    sender: str | None = Field(default=None, max_length=254)
    subject: str = Field(default="", max_length=MAX_SUBJECT_CHARS)
    body: str | None = Field(default=None, max_length=MAX_EMAIL_BODY_CHARS)

    @model_validator(mode="after")
    def _one_kind(self) -> "SendEmailIn":
        if self.sample is not None:
            if self.sender is not None or self.body is not None or self.subject:
                raise ValueError("send either a sample or a free-text email, not both")
            return self
        if self.sender is None or self.body is None or not self.body.strip():
            raise ValueError("a free-text email needs a sender and a body")
        return self


class LineChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_index: int = Field(ge=0)
    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE_CHARS)
    quantity: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    remove: bool = False

    @model_validator(mode="after")
    def _one_change(self) -> "LineChangeIn":
        if self.remove and (self.code is not None or self.quantity is not None):
            raise ValueError("remove cannot be combined with code or quantity")
        if not self.remove and self.code is None and self.quantity is None:
            raise ValueError("a line change needs a code, a quantity or remove")
        return self


class ApproveIn(BaseModel):
    """Also the body of a submit: the changes are kept and the draft waits for someone else's decision."""

    model_config = ConfigDict(extra="forbid")

    persona: PersonaKey
    changes: list[LineChangeIn] = Field(default=[], max_length=MAX_LINE_CHANGES)

    @model_validator(mode="after")
    def _one_change_per_line(self) -> "ApproveIn":
        indexes = [change.line_index for change in self.changes]
        if len(indexes) != len(set(indexes)):
            raise ValueError("each line can be changed only once")
        return self


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: PersonaKey
    reason: RejectReason
    comment: str | None = Field(default=None, max_length=MAX_COMMENT_CHARS)
    notify_client: bool | None = None


class SendReplyIn(BaseModel):
    """text=None sends the draft as it is."""

    model_config = ConfigDict(extra="forbid")

    persona: PersonaKey
    text: str | None = Field(default=None, min_length=1, max_length=MAX_REPLY_CHARS)


class DiscardReplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: PersonaKey
