import logging
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import date

from orderdesk.catalogue.ports import NotADraft
from orderdesk.catalogue.scoring import rank_products
from orderdesk.catalogue.text import code_key
from orderdesk.domain.catalogue import Candidate, Customer, PastOrder, PastOrderLine, Product
from orderdesk.domain.orders import ClientOrder, OrderState
from orderdesk.domain.quotation import QuotationLine, QuotationRequest
from orderdesk.odoo.client import OdooClient

LOGGER = logging.getLogger(__name__)
CATALOGUE_CACHE_SECONDS = 300
ODOO_UOM = {
    "units": "piece",
    "unit": "piece",
    "m": "meter",
    "meter": "meter",
    "meters": "meter",
    "kg": "kg",
    "t": "tonne",
    "l": "liter",
    "liter": "liter",
    "liters": "liter",
}
SEED_ORIGIN_PREFIX = "OrderDesk seed"
ODOO_STATES: dict[str, OrderState] = {"draft": "draft", "sent": "draft", "sale": "confirmed", "cancel": "cancelled"}
DRAFT_STATES = ("draft", "sent")  # a quotation, sent to the client or not: OrderDesk may still change it


def ilike_exact(value: str) -> str:
    """Escape LIKE wildcards, so =ilike compares the text itself, ignoring case only."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class OdooAdapter:
    """ErpPort + ProductSearch + ErpWriter on Odoo 19."""

    def __init__(
        self,
        client: OdooClient,
        cache_seconds: float = CATALOGUE_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.cache_seconds = cache_seconds
        self.clock = clock
        self._cache: dict[str, tuple[Product, int, bool]] = {}
        self._id_cache: dict[int, Product] = {}
        self._loaded_at: float | None = None

    def close(self) -> None:
        self.client.close()

    def refresh(self) -> None:
        self._loaded_at = None
        self._catalogue()

    def _catalogue(self) -> dict[str, tuple[Product, int, bool]]:
        now = self.clock()
        if self._loaded_at is not None and now - self._loaded_at < self.cache_seconds:
            return self._cache

        records = self.client.call(
            "product.product",
            "search_read",
            domain=[["active", "in", [True, False]]],
            fields=[
                "id",
                "default_code",
                "name",
                "product_template_attribute_value_ids",
                "uom_id",
                "active",
                "lst_price",
                "sale_ok",
            ],
            context={"active_test": False},
        )
        all_value_ids: list[int] = []
        for record in records:
            all_value_ids.extend(record.get("product_template_attribute_value_ids") or [])

        value_names: dict[int, str] = {}
        if all_value_ids:
            value_records = self.client.call(
                "product.template.attribute.value",
                "search_read",
                domain=[["id", "in", sorted(set(all_value_ids))]],
                fields=["id", "name"],
            )
            value_names = {int(record["id"]): str(record.get("name") or "") for record in value_records}

        cache: dict[str, tuple[Product, int, bool]] = {}
        id_cache: dict[int, Product] = {}
        for record in records:
            default_code = record.get("default_code")
            if not default_code:
                continue
            name = record.get("name") or ""
            value_ids = record.get("product_template_attribute_value_ids") or []
            finish_names = [value_names[value_id] for value_id in value_ids if value_names.get(value_id)]
            uom = record.get("uom_id")
            uom_name = uom[1].lower() if isinstance(uom, list) and uom and uom[1] else ""
            list_price = record.get("lst_price")
            active = bool(record.get("active", True))
            sale_ok = bool(record.get("sale_ok", True))
            product = Product(
                code=str(default_code),
                name=str(name),
                family=str(name),
                finish=", ".join(finish_names) or None,
                uom=ODOO_UOM.get(uom_name, "other"),
                active=active,
                list_price=float(list_price) if list_price not in (False, None) else None,
            )
            key = code_key(product.code)
            cache[key] = (product, int(record["id"]), sale_ok)
            id_cache[int(record["id"])] = product

        self._cache = cache
        self._id_cache = id_cache
        self._loaded_at = now
        return cache

    def get_product(self, code: str) -> Product | None:
        entry = self._catalogue().get(code_key(code))
        if entry is None:
            return None
        product, _odoo_id, sale_ok = entry
        return product if sale_ok else None

    def search(self, text: str, limit: int) -> list[Candidate]:
        products = [product for product, _odoo_id, sale_ok in self._catalogue().values() if sale_ok]
        return rank_products(products, text, limit)

    def find_customer(self, email: str) -> Customer | None:
        rows = self.client.call(
            "res.partner",
            "search_read",
            domain=[["email", "=ilike", ilike_exact(email.strip())]],
            fields=["commercial_partner_id"],
            order="id",
            limit=1,
        )
        if not rows:
            return None
        commercial = rows[0].get("commercial_partner_id")
        if not isinstance(commercial, list) or len(commercial) < 2:
            return None
        return Customer(id=int(commercial[0]), name=str(commercial[1]))

    def _read_orders(self, domain: list, limit: int) -> list[tuple[dict, list[PastOrderLine]]]:
        """sale.order records matching domain, newest first, each with its product lines."""
        orders = self.client.call(
            "sale.order",
            "search_read",
            domain=domain,
            fields=["id", "name", "date_order", "client_order_ref", "state"],
            order="date_order desc, id desc",
            limit=limit,
        )
        if not orders:
            return []
        ids = [int(order["id"]) for order in orders]
        line_rows = self.client.call(
            "sale.order.line",
            "search_read",
            domain=[["order_id", "in", ids], ["display_type", "=", False]],
            fields=["order_id", "product_id", "product_uom_qty"],
            order="order_id, sequence, id",
        )

        self._catalogue()
        line_product_ids = {
            int(line["product_id"][0]) for line in line_rows if isinstance(line.get("product_id"), list)
        }
        if not line_product_ids <= self._id_cache.keys():
            self.refresh()  # once per call, even if several products are missing

        result: list[tuple[dict, list[PastOrderLine]]] = []
        for order in orders:
            order_id = int(order["id"])
            lines: list[PastOrderLine] = []
            for line in line_rows:
                if not isinstance(line.get("order_id"), list) or int(line["order_id"][0]) != order_id:
                    continue
                product_field = line.get("product_id")
                if not isinstance(product_field, list) or not product_field:
                    continue
                pid = int(product_field[0])
                product = self._id_cache.get(pid)
                if product is None:
                    LOGGER.warning("unknown Odoo product in order %s product id %s", order.get("name"), pid)
                    continue
                quantity = line.get("product_uom_qty")
                lines.append(
                    PastOrderLine(
                        code=product.code,
                        name=product.name,
                        finish=product.finish,
                        quantity=float(quantity) if quantity not in (False, None) else 0.0,
                    )
                )
            result.append((order, lines))
        return result

    @staticmethod
    def _order_date(order: dict) -> date:
        return date.fromisoformat(str(order.get("date_order") or "")[:10])

    def past_orders(self, customer_id: int, limit: int) -> list[PastOrder]:
        domain = [["partner_id", "child_of", customer_id], ["state", "=", "sale"]]
        return [
            PastOrder(
                order_id=str(order.get("name") or ""),
                date=self._order_date(order),
                client_ref=order.get("client_order_ref") or None,
                lines=lines,
            )
            for order, lines in self._read_orders(domain, limit)
        ]

    def client_orders(self, customer_id: int, limit: int) -> list[ClientOrder]:
        domain = [["partner_id", "child_of", customer_id], ["state", "in", list(ODOO_STATES)]]
        return [
            ClientOrder(
                order_id=str(order.get("name") or ""),
                state=ODOO_STATES[str(order.get("state"))],
                date=self._order_date(order),
                client_ref=order.get("client_order_ref") or None,
                lines=lines,
            )
            for order, lines in self._read_orders(domain, limit)
        ]

    def get_client_order(self, customer_id: int, order_id: str) -> ClientOrder | None:
        wanted = code_key(order_id)
        return next((o for o in self.client_orders(customer_id, 200) if code_key(o.order_id) == wanted), None)

    def _own_order(self, quotation_id: str, customer_id: int) -> tuple[int, str]:
        """(Odoo id, state) of this customer's sale order with this name, or NotADraft."""
        rows = self.client.call(
            "sale.order",
            "search_read",
            domain=[["name", "=", quotation_id.strip()], ["partner_id", "child_of", customer_id]],
            fields=["id", "state"],
            limit=1,
        )
        if not rows:
            raise NotADraft(f"{quotation_id} is not an order of customer {customer_id}")
        return int(rows[0]["id"]), str(rows[0].get("state"))

    def _line_values(self, line: QuotationLine) -> dict:
        entry = self._catalogue().get(code_key(line.code))
        if entry is None:
            self.refresh()
            entry = self._catalogue().get(code_key(line.code))
        if entry is None or not entry[2]:
            raise LookupError(f"product {line.code} not found in Odoo")
        values: dict = {"product_id": entry[1], "product_uom_qty": line.quantity}
        if line.unit_price is not None:
            values["price_unit"] = line.unit_price
        return values

    def update_draft_quotation(self, quotation_id: str, customer_id: int, lines: list[QuotationLine]) -> None:
        if not lines:
            raise ValueError("an amended quotation needs at least one line")
        odoo_id, state = self._own_order(quotation_id, customer_id)
        if state not in DRAFT_STATES:
            raise NotADraft(f"{quotation_id} is {state}, not a draft")
        commands: list = [[5, 0, 0]]  # remove every line, then create the new ones
        commands.extend([0, 0, self._line_values(line)] for line in lines)
        self.client.call("sale.order", "write", ids=[odoo_id], vals={"order_line": commands})

    def customer_lock(self, customer_id: int) -> AbstractContextManager[None]:
        """Odoo offers no lock we can hold across calls: best effort (the duplicate check still runs just before
        the write). This adapter is tested in CI only; sandboxes write to Postgres, which locks."""
        return nullcontext()

    def quotation_for_origin(self, origin: str) -> str | None:
        found = self.client.call(
            "sale.order", "search_read", domain=[["origin", "=", origin]], fields=["name"], limit=1
        )
        return str(found[0]["name"]) if found else None

    def cancel_draft_quotation(self, quotation_id: str, customer_id: int) -> None:
        odoo_id, state = self._own_order(quotation_id, customer_id)
        if state == "cancel":
            return
        if state not in DRAFT_STATES:
            raise NotADraft(f"{quotation_id} is {state}, not a draft")
        self.client.call("sale.order", "action_cancel", ids=[odoo_id])

    def get_order(self, customer_id: int, order_id: str) -> PastOrder | None:
        wanted = code_key(order_id)
        return next((order for order in self.past_orders(customer_id, 200) if code_key(order.order_id) == wanted), None)

    def find_order_by_client_ref(self, customer_id: int, client_ref: str) -> PastOrder | None:
        wanted = code_key(client_ref)
        return next(
            (
                order
                for order in self.past_orders(customer_id, 200)
                if order.client_ref is not None and code_key(order.client_ref) == wanted
            ),
            None,
        )

    def create_draft_quotation(self, request: QuotationRequest) -> str:
        existing = self.client.call(
            "sale.order",
            "search_read",
            domain=[["origin", "=", request.origin]],
            fields=["name"],
            limit=1,
        )
        if existing:
            return str(existing[0]["name"])

        order_lines = [[0, 0, self._line_values(line)] for line in request.lines]

        created = self.client.call(
            "sale.order",
            "create",
            vals_list=[
                {
                    "partner_id": request.customer_id,
                    "client_order_ref": request.client_ref or False,
                    "origin": request.origin,
                    "order_line": order_lines,
                }
            ],
        )
        if not isinstance(created, list) or len(created) != 1:
            raise RuntimeError("Odoo create did not return one sale order id")
        order_id = int(created[0])
        row = self.client.call(
            "sale.order",
            "search_read",
            domain=[["id", "=", order_id]],
            fields=["name", "state"],
            limit=1,
        )
        if not row:
            raise RuntimeError("Odoo created sale order could not be read")
        if row[0].get("state") != "draft":
            raise RuntimeError("Odoo sale order is not a draft")
        return str(row[0]["name"])
