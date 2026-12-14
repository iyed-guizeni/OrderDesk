"""The reply to the client after a review: drafted by the LLM (opening/closing) and code (facts), sent by a person."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from orderdesk.domain.handoff import Handoff
from orderdesk.domain.persona import Role

Language = Literal["fr", "en"]
ReplyKind = Literal[
    "confirmation", "rejection", "quote", "acknowledgement", "amended", "cancelled", "change_refused"
]  # change_refused: a person rejected an amendment or a cancellation; the order stays as it was
MAX_REPLY_CHARS = 5_000


class ReplyText(BaseModel):
    """What the LLM writes. Field descriptions reach the model (schema bound as a tool)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    language: Language = Field(description="The language of the client's email: fr or en.")
    opening: str = Field(
        description="Greeting and one or two sentences of thanks. No numbers, codes, prices, dates or references."
    )
    closing: str = Field(description="One closing sentence and the sign-off of the sales team. No numbers.")


class ReplyDraft(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: ReplyKind
    language: Language
    subject: str
    body: str
    drafted_by: Literal["llm", "template"]


class ReplyDecision(BaseModel):
    """A person's answer at the reply gate. text=None sends the draft as it is."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["send", "discard"]
    reviewer: str = Field(min_length=1)
    text: str | None = None
    role: Role | None = None  # for the audit log; None: an operator tool (the CLI)


class StoredReply(BaseModel):
    model_config = ConfigDict(frozen=True)

    email_id: int
    kind: ReplyKind
    language: Language
    subject: str
    draft_body: str
    drafted_by: Literal["llm", "template"]
    status: Literal["waiting", "deciding", "sent", "discarded"]
    final_body: str | None
    decided_by: str | None
    created_at: datetime
    decided_at: datetime | None
    handoff: Handoff | None = None  # internal note shown to the company with an acknowledgement, never sent
