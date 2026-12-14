"""Amendments and cancellations: which existing order the client means, and what they want changed.

- ClientOrder: one of the client's orders as the ERP holds it, a draft quotation OR a confirmed order.
- LinkProposal: the Linker agent's answer (checked by code before it is used).
- LinkedOrder: the order the email is about, with how it was found.
- OrderChanges: what the model read in the email (line numbers of the linked order, never product codes).
"""

import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from orderdesk.domain.catalogue import PastOrderLine

OrderState = Literal["draft", "confirmed", "cancelled"]
FoundBy = Literal["reference", "agent"]
ChangeKind = Literal["amend", "cancel"]
LineMark = Literal["kept", "changed", "added"]  # how a line of an amended order relates to the order today
NO_ORDER = "NONE"


class ClientOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    order_id: str  # "DRAFT-0003" for an OrderDesk draft quotation, "SO-1042" for a confirmed order
    state: OrderState
    date: datetime.date
    client_ref: str | None = None  # the client's own PO number
    lines: list[PastOrderLine]


class LinkProposal(BaseModel):
    """The Linker agent's final answer. Field descriptions reach the model (schema bound as a tool)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence: str = Field(
        description="The tool result rows and the client's words that show which order it is. Required, also for NONE."
    )
    order_id: str = Field(
        description=f"The order id copied exactly from a tool result, or {NO_ORDER} when no order clearly fits."
    )


class LinkedOrder(BaseModel):
    model_config = ConfigDict(frozen=True)

    order: ClientOrder
    found_by: FoundBy
    evidence: str


ChangeAction = Literal["set_quantity", "replace_product", "remove_line", "add_line"]


class LineChangeRequest(BaseModel):
    """One change the client asks for. Field order matters: the model quotes before it decides."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence: str = Field(description="The client's exact words for this change, copied from the email.")
    action: ChangeAction = Field(
        description=(
            "set_quantity: a new quantity for a line. replace_product: another product or finish for a line. "
            "remove_line: take a line out. add_line: a product that is not in the order yet."
        )
    )
    line: int | None = Field(
        default=None, description="The line number from <order> the change is about. None only for add_line."
    )
    quantity: float | None = Field(
        default=None, description="The new quantity, for set_quantity and add_line (and replace_product if given)."
    )
    product_text: str | None = Field(
        default=None,
        description=(
            "For replace_product and add_line: the full wording of the wanted product, e.g. the product name "
            "from <order> with the new finish. No product code."
        ),
    )
    reference_text: str | None = Field(
        default=None,
        description=(
            "For add_line, when the client names no product but points to an earlier order "
            "('comme d'habitude', 'the same as last time'): those exact words."
        ),
    )


class OrderChanges(BaseModel):
    """What the model reads in an amendment or a cancellation email, about the order in <order>."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence: str = Field(description="The client's exact words that ask for the change or the cancellation.")
    cancel_whole_order: bool = Field(description="True only if the client cancels the whole order.")
    changes: list[LineChangeRequest] = Field(
        default=[], description="The changes to the order's lines. Empty when the whole order is cancelled."
    )
