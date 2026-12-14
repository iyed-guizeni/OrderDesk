"""The hand-off: emails OrderDesk does not process itself go to a colleague with a short internal note.

The note is for the company, never for the client. The client gets an acknowledgement reply that a person sends.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Team = Literal["sales", "after_sales", "accounting", "logistics", "none"]
Priority = Literal["normal", "urgent"]
MAX_SUMMARY_CHARS = 400


class HandoffNote(BaseModel):
    """What the LLM writes. Field descriptions reach the model (schema bound as a tool); summary comes first so the
    model reads the email before it picks a team."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    summary: str = Field(
        description=(
            "One or two plain sentences, in English, for the colleague who takes over: what the client asks for or "
            "reports, with the product and order references the client wrote. No guesses, no advice."
        )
    )
    team: Team = Field(
        description=(
            "Who takes over. sales: questions, changes or cancellations of orders, mixed requests. "
            "after_sales: defect, leak, broken or missing part, wrong item, warranty, return. "
            "accounting: invoices, payments, credit notes. logistics: delivery dates and tracking. "
            "none: advertising, newsletters, automatic notifications, not a client."
        )
    )
    priority: Priority = Field(
        description=(
            "urgent only if the client reports a leak or a safety problem, a blocked site or customer, "
            "or writes that it is urgent. Otherwise normal."
        )
    )


class Handoff(BaseModel):
    """The note kept in the workflow state, with who wrote it (the model, or code when the model was unavailable)."""

    model_config = ConfigDict(frozen=True)

    label: str  # the classification label that led here
    team: Team
    priority: Priority
    summary: str | None  # None when code wrote the note
    written_by: Literal["llm", "code"]
    # amendments and cancellations OrderDesk does not apply itself: the order found (written by code), or why not
    order_id: str | None = None
    order_state: str | None = None  # draft | confirmed | cancelled
    order_note: str | None = None  # e.g. "the email names no order reference"


# When no model is available, the label alone decides the team.
TEAM_FOR_LABEL: dict[str, Team] = {
    "after_sales": "after_sales",
    "amendment": "sales",
    "cancellation": "sales",
    "quote_request": "sales",
    "new_order": "sales",
    "other": "sales",
}
