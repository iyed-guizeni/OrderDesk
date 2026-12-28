"""A catalogue held in memory: tests, Studio and demo sandboxes.

It implements ErpPort, ErpWriter, ProductSearch, AliasStore and AliasWriter. The real ones (Odoo adapter,
Postgres full-text + pgvector search, the product_synonyms table) keep the same methods.
"""

import datetime
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager

from orderdesk.catalogue.ports import NotADraft
from orderdesk.catalogue.scoring import rank_products
from orderdesk.catalogue.text import code_key, normalize
from orderdesk.domain.catalogue import Candidate, Customer, PastOrder, PastOrderLine, Product
from orderdesk.domain.orders import ClientOrder
from orderdesk.domain.quotation import AliasOutcome, QuotationLine, QuotationRequest

DRAFT_PREFIX = "DRAFT"


class MemoryCatalogue:
    def __init__(
        self,
        products: Iterable[Product],
        customers: Mapping[str, Customer] | None = None,  # email address -> customer
        aliases: Mapping[tuple[int, str], str] | None = None,  # (customer id, client words) -> product code
        past_orders: Mapping[int, Iterable[PastOrder]] | None = None,  # customer id -> confirmed orders
        today: Callable[[], datetime.date] = datetime.date.today,
    ) -> None:
        self._today = today
        self._products = {code_key(p.code): p for p in products}
        self._customers = {email.lower(): customer for email, customer in (customers or {}).items()}
        self._aliases = {(cid, normalize(text)): code for (cid, text), code in (aliases or {}).items()}
        self._orders = {
            cid: sorted(orders, key=lambda o: o.date, reverse=True) for cid, orders in (past_orders or {}).items()
        }
        self._draft_ids_by_origin: dict[str, str] = {}
        self._draft_quotations: dict[str, QuotationRequest] = {}
        self._draft_states: dict[str, str] = {}  # quotation id -> "draft" | "cancelled"
        self._draft_dates: dict[str, datetime.date] = {}
        self._alias_events: dict[tuple[int, int, str], str] = {}
        self._write_lock = threading.Lock()  # one write block at a time (customer_lock)

    def find_customer(self, email: str) -> Customer | None:
        return self._customers.get(email.strip().lower())

    def get_product(self, code: str) -> Product | None:
        return self._products.get(code_key(code))

    def past_orders(self, customer_id: int, limit: int) -> list[PastOrder]:
        return self._orders.get(customer_id, [])[:limit]

    def get_order(self, customer_id: int, order_id: str) -> PastOrder | None:
        wanted = code_key(order_id)
        return next((o for o in self._orders.get(customer_id, []) if code_key(o.order_id) == wanted), None)

    def find_order_by_client_ref(self, customer_id: int, client_ref: str) -> PastOrder | None:
        wanted = code_key(client_ref)
        return next(
            (
                order
                for order in self._orders.get(customer_id, [])
                if order.client_ref is not None and code_key(order.client_ref) == wanted
            ),
            None,
        )

    def _past_line(self, line: QuotationLine) -> PastOrderLine:
        product = self.get_product(line.code)
        return PastOrderLine(
            code=line.code,
            name=product.name if product is not None else line.code,
            finish=product.finish if product is not None else None,
            quantity=line.quantity,
        )

    def _draft_order(self, quotation_id: str) -> ClientOrder:
        request = self._draft_quotations[quotation_id]
        return ClientOrder(
            order_id=quotation_id,
            state="draft" if self._draft_states[quotation_id] == "draft" else "cancelled",
            date=self._draft_dates[quotation_id],
            client_ref=request.client_ref,
            lines=[self._past_line(line) for line in request.lines],
        )

    def client_orders(self, customer_id: int, limit: int) -> list[ClientOrder]:
        drafts = [  # newest first: the ids grow with each draft
            self._draft_order(qid)
            for qid in reversed(self._draft_quotations)
            if self._draft_quotations[qid].customer_id == customer_id
        ]
        confirmed = [
            ClientOrder(order_id=o.order_id, state="confirmed", date=o.date, client_ref=o.client_ref, lines=o.lines)
            for o in self._orders.get(customer_id, [])
        ]
        # sorted() is stable: on the same day, drafts (newer, written by OrderDesk) stay before confirmed orders
        return sorted([*drafts, *confirmed], key=lambda order: order.date, reverse=True)[:limit]

    def get_client_order(self, customer_id: int, order_id: str) -> ClientOrder | None:
        wanted = code_key(order_id)
        return next(
            (
                o
                for o in self.client_orders(customer_id, len(self._draft_quotations) + 1000)
                if code_key(o.order_id) == wanted
            ),
            None,
        )

    def search(self, text: str, limit: int) -> list[Candidate]:
        return rank_products(self._products.values(), text, limit)

    def find_alias(self, customer_id: int, text: str) -> str | None:
        return self._aliases.get((customer_id, normalize(text)))

    @property
    def draft_quotations(self) -> dict[str, QuotationRequest]:
        return dict(self._draft_quotations)

    def create_draft_quotation(self, request: QuotationRequest) -> str:
        existing = self._draft_ids_by_origin.get(request.origin)
        if existing is not None:
            return existing

        quotation_id = f"{DRAFT_PREFIX}-{len(self._draft_quotations) + 1:04d}"
        self._draft_ids_by_origin[request.origin] = quotation_id
        self._draft_quotations[quotation_id] = request
        self._draft_states[quotation_id] = "draft"
        self._draft_dates[quotation_id] = self._today()
        return quotation_id

    @contextmanager
    def customer_lock(self, customer_id: int) -> Iterator[None]:
        with self._write_lock:  # in memory, one lock for every customer is enough
            yield

    def quotation_for_origin(self, origin: str) -> str | None:
        return self._draft_ids_by_origin.get(origin)

    def _own_draft(self, quotation_id: str, customer_id: int) -> str:
        """The stored id of this customer's quotation, or NotADraft."""
        stored = next((qid for qid in self._draft_quotations if code_key(qid) == code_key(quotation_id)), None)
        if stored is None or self._draft_quotations[stored].customer_id != customer_id:
            raise NotADraft(f"{quotation_id} is not a draft quotation of customer {customer_id}")
        return stored

    def update_draft_quotation(self, quotation_id: str, customer_id: int, lines: list[QuotationLine]) -> None:
        stored = self._own_draft(quotation_id, customer_id)
        if self._draft_states[stored] != "draft":
            raise NotADraft(f"{quotation_id} is {self._draft_states[stored]}, not a draft")
        request = self._draft_quotations[stored]
        self._draft_quotations[stored] = request.model_copy(update={"lines": list(lines)})

    def cancel_draft_quotation(self, quotation_id: str, customer_id: int) -> None:
        stored = self._own_draft(quotation_id, customer_id)
        self._draft_states[stored] = "cancelled"

    def draft_state(self, quotation_id: str) -> str:
        return self._draft_states[quotation_id]

    def learn_alias(self, customer_id: int, text: str, code: str, email_id: int) -> AliasOutcome:
        text_norm = normalize(text)
        if not text_norm:
            raise ValueError("alias text has no normalised words")
        event_key = (email_id, customer_id, text_norm)
        recorded = self._alias_events.get(event_key)
        if recorded is not None:
            return recorded

        key = (customer_id, text_norm)
        existing = self._aliases.get(key)
        if existing is None:
            self._aliases[key] = code
            outcome: AliasOutcome = "learned"
        elif existing == code:
            outcome = "unchanged"
        else:
            del self._aliases[key]
            outcome = "forgotten"
        self._alias_events[event_key] = outcome
        return outcome
