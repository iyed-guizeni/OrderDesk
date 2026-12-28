"""What the resolver needs from the outside world. Implemented by MemoryCatalogue today; Odoo and Postgres later."""

from contextlib import AbstractContextManager
from typing import Protocol

from orderdesk.domain.catalogue import Candidate, Customer, PastOrder, Product
from orderdesk.domain.orders import ClientOrder
from orderdesk.domain.quotation import AliasOutcome, QuotationLine, QuotationRequest


class NotADraft(Exception):
    """The order is not (or no longer) a draft quotation of this customer: OrderDesk never changes it."""


class ErpPort(Protocol):
    """One instance per tenant: a method never returns another tenant's data."""

    def find_customer(self, email: str) -> Customer | None:
        """The customer this email address belongs to, or None."""
        ...

    def get_product(self, code: str) -> Product | None:
        """The product with exactly this reference, ignoring case, spaces and dashes; or None."""
        ...

    def past_orders(self, customer_id: int, limit: int) -> list[PastOrder]:
        """This customer's CONFIRMED orders, most recent first (no drafts, no cancelled orders)."""
        ...

    def get_order(self, customer_id: int, order_id: str) -> PastOrder | None:
        """One confirmed order, only if it belongs to this customer; otherwise None."""
        ...

    def find_order_by_client_ref(self, customer_id: int, client_ref: str) -> PastOrder | None:
        """This customer's confirmed order with this PO number, compared with code_key; or None."""
        ...


class OrderBook(Protocol):
    """All of a customer's orders, drafts included: what amendments and cancellations are about."""

    def client_orders(self, customer_id: int, limit: int) -> list[ClientOrder]:
        """This customer's draft quotations, confirmed and cancelled orders, most recent first."""
        ...

    def get_client_order(self, customer_id: int, order_id: str) -> ClientOrder | None:
        """One order of any state, only if it belongs to this customer (order id compared with code_key)."""
        ...


class ProductSearch(Protocol):
    def search(self, text: str, limit: int) -> list[Candidate]:
        """Best matches for the client's words, best first, scores between 0 and 1."""
        ...


class AliasStore(Protocol):
    def find_alias(self, customer_id: int, text: str) -> str | None:
        """The product code a person already approved for these words from this customer, or None."""
        ...


class ErpWriter(Protocol):
    """The ONLY way OrderDesk writes to the ERP. Given to the write_draft node alone, never to an agent."""

    def create_draft_quotation(self, request: QuotationRequest) -> str:
        """Create a DRAFT quotation (never a confirmed order) and return its ERP id.
        Idempotent: if a quotation with this origin already exists, return its id and create nothing."""
        ...

    def update_draft_quotation(self, quotation_id: str, customer_id: int, lines: list[QuotationLine]) -> None:
        """Replace the lines of this customer's DRAFT quotation. Raises NotADraft for any other order.
        Idempotent: writing the same lines again changes nothing."""
        ...

    def cancel_draft_quotation(self, quotation_id: str, customer_id: int) -> None:
        """Cancel this customer's DRAFT quotation. Raises NotADraft for a confirmed or unknown order.
        Idempotent: an already cancelled quotation stays cancelled."""
        ...

    def customer_lock(self, customer_id: int) -> AbstractContextManager[None]:
        """Writes for this customer take turns inside the block: two approvals for the same client never check
        for duplicates and write at the same time. Other customers never wait."""
        ...

    def quotation_for_origin(self, origin: str) -> str | None:
        """The id of the quotation already written for this origin (this email), or None."""
        ...


class AliasWriter(Protocol):
    """Remembers a person's approval. Given to the learn node alone."""

    def learn_alias(self, customer_id: int, text: str, code: str, email_id: int) -> AliasOutcome:
        """A person approved this product for these words; the text is normalised like find_alias's.
        No alias yet -> store it ("learned"). Same code -> nothing ("unchanged").
        ANOTHER code -> DELETE the alias ("forgotten"): unclear words go back to search, never to a guess.
        Idempotent per email: calling again with the same email and words returns the first outcome
        and changes nothing."""
        ...


class Catalogue(ErpPort, OrderBook, ProductSearch, Protocol):
    """What the graph reads from an ERP: products, customers, orders, and product search."""


class SynonymStore(AliasStore, AliasWriter, Protocol):
    """One synonym adapter used for both alias lookup and learning."""
