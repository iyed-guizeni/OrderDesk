from uuid import uuid4

import pytest

from orderdesk.catalogue.ports import NotADraft
from orderdesk.config import load_odoo_settings
from orderdesk.db.connection import connect
from orderdesk.db.demo_erp import PostgresDemoErp, seed_catalogue
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.domain.quotation import QuotationLine, QuotationRequest
from orderdesk.odoo.adapter import OdooAdapter
from orderdesk.odoo.client import OdooClient
from orderdesk.odoo.seed import seed_odoo_demo
from orderdesk.profiles.demo_catalogue import (
    DEMO_CUSTOMERS,
    DEMO_PAST_ORDERS,
    DEMO_PRODUCTS,
    make_demo_catalogue,
)
from tests.integration.helpers import TEST_TENANT

pytestmark = pytest.mark.integration


@pytest.fixture(params=["memory", "postgres", pytest.param("odoo", marks=pytest.mark.odoo)])
def backend(request, database_url: str):
    if request.param == "memory":
        yield make_demo_catalogue()
        return
    if request.param == "postgres":
        conn = connect(database_url)
        try:
            seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
            yield PostgresContractBackend(conn)
        finally:
            conn.close()
        return
    settings = load_odoo_settings()
    client = OdooClient(settings.url, settings.database, settings.api_key)
    seed_odoo_demo(client)
    adapter = OdooAdapter(client)
    yield OdooContractBackend(adapter)
    adapter.close()


class PostgresContractBackend:
    def __init__(self, conn) -> None:
        erp = PostgresDemoErp(conn, TEST_TENANT)
        self.erp = erp
        self.writer = PostgresDrafts(conn, TEST_TENANT)

    def find_customer(self, email):
        return self.erp.find_customer(email)

    def get_product(self, code):
        return self.erp.get_product(code)

    def past_orders(self, customer_id, limit):
        return self.erp.past_orders(customer_id, limit)

    def get_order(self, customer_id, order_id):
        return self.erp.get_order(customer_id, order_id)

    def find_order_by_client_ref(self, customer_id, client_ref):
        return self.erp.find_order_by_client_ref(customer_id, client_ref)

    def search(self, text, limit):
        return self.erp.search(text, limit)

    def create_draft_quotation(self, request):
        return self.writer.create_draft_quotation(request)

    def client_orders(self, customer_id, limit):
        return self.erp.client_orders(customer_id, limit)

    def get_client_order(self, customer_id, order_id):
        return self.erp.get_client_order(customer_id, order_id)

    def update_draft_quotation(self, quotation_id, customer_id, lines):
        return self.writer.update_draft_quotation(quotation_id, customer_id, lines)

    def cancel_draft_quotation(self, quotation_id, customer_id):
        return self.writer.cancel_draft_quotation(quotation_id, customer_id)

    def customer_lock(self, customer_id):
        return self.writer.customer_lock(customer_id)

    def quotation_for_origin(self, origin):
        return self.writer.quotation_for_origin(origin)


class OdooContractBackend:
    def __init__(self, adapter: OdooAdapter) -> None:
        self.erp = adapter
        self.writer = adapter

    def find_customer(self, email):
        return self.erp.find_customer(email)

    def get_product(self, code):
        return self.erp.get_product(code)

    def past_orders(self, customer_id, limit):
        return self.erp.past_orders(customer_id, limit)

    def get_order(self, customer_id, order_id):
        return self.erp.get_order(customer_id, order_id)

    def find_order_by_client_ref(self, customer_id, client_ref):
        return self.erp.find_order_by_client_ref(customer_id, client_ref)

    def search(self, text, limit):
        return self.erp.search(text, limit)

    def create_draft_quotation(self, request):
        return self.writer.create_draft_quotation(request)

    def client_orders(self, customer_id, limit):
        return self.erp.client_orders(customer_id, limit)

    def get_client_order(self, customer_id, order_id):
        return self.erp.get_client_order(customer_id, order_id)

    def update_draft_quotation(self, quotation_id, customer_id, lines):
        return self.writer.update_draft_quotation(quotation_id, customer_id, lines)

    def cancel_draft_quotation(self, quotation_id, customer_id):
        return self.writer.cancel_draft_quotation(quotation_id, customer_id)

    def customer_lock(self, customer_id):
        return self.writer.customer_lock(customer_id)

    def quotation_for_origin(self, origin):
        return self.writer.quotation_for_origin(origin)


def test_get_product_ignores_case_spaces_and_dashes(backend) -> None:
    product = backend.get_product("pf-60375")
    assert product is not None
    assert product.code == "PF60375"
    assert product.family == "Mitigeur lavabo Profilo"
    assert product.finish == "chrome"
    assert product.list_price == 175.0
    assert product.uom == "piece"


def test_get_product_unknown_returns_none(backend) -> None:
    assert backend.get_product("UNKNOWN") is None


def test_variants_keep_their_finish(backend) -> None:
    product = backend.get_product("PF60376")
    assert product is not None
    assert product.finish == "noir brossé"


def test_uom_meter(backend) -> None:
    product = backend.get_product("FLX-150")
    assert product is not None
    assert product.uom == "meter"


def test_find_customer_ignores_case(backend) -> None:
    customer = backend.find_customer("ACHATS@Sanitaire-Rhone.example")
    assert customer is not None
    assert customer.name == "Sanitaire Rhône"


def test_find_customer_does_not_treat_underscore_as_wildcard(backend) -> None:
    assert backend.find_customer("achats@sanitaire_rhone.example") is None


def test_find_customer_unknown_returns_none(backend) -> None:
    assert backend.find_customer("unknown@example.com") is None


def test_past_orders_most_recent_first(backend) -> None:
    customer = backend.find_customer("contact@bains-and-co.example")
    orders = backend.past_orders(customer.id, 10)
    assert [order.client_ref for order in orders[:2]] == ["BC-2187", None]
    first = orders[0]
    assert {line.code: line.quantity for line in first.lines} == {"CAR-35": 4, "PF60375": 2}


def test_past_orders_limit(backend) -> None:
    customer = backend.find_customer("contact@bains-and-co.example")
    assert len(backend.past_orders(customer.id, 1)) == 1


def test_get_order_only_for_its_customer(backend) -> None:
    bains = backend.find_customer("contact@bains-and-co.example")
    sanitaire = backend.find_customer("ACHATS@Sanitaire-Rhone.example")
    order_id = backend.past_orders(bains.id, 10)[0].order_id
    assert backend.get_order(bains.id, order_id) is not None
    assert backend.get_order(sanitaire.id, order_id) is None


def test_find_order_by_client_ref_uses_code_key(backend) -> None:
    customer = backend.find_customer("contact@bains-and-co.example")
    assert backend.find_order_by_client_ref(customer.id, "bc 2187") is not None


def test_search_best_match_first(backend) -> None:
    results = backend.search("mitigeur lavabo profilo noir mat", 5)
    assert results[0].product.code == "PF60377"
    assert results[0].score == 1.0


def test_search_empty_text_returns_nothing(backend) -> None:
    assert backend.search("", 5) == []


def test_draft_quotation_is_idempotent_and_never_a_confirmed_order(backend, request_backend=None) -> None:
    customer = backend.find_customer("ACHATS@Sanitaire-Rhone.example")
    origin = f"OrderDesk {TEST_TENANT}-{uuid4()}"
    request = QuotationRequest(
        origin=origin,
        customer_id=customer.id,
        client_ref="CONTRACT",
        lines=[QuotationLine(code="PF60375", quantity=1, unit_price=175.0)],
    )
    assert backend.quotation_for_origin(origin) is None
    with backend.customer_lock(customer.id):  # the duplicate check and the write happen inside this block
        first = backend.create_draft_quotation(request)
    second = backend.create_draft_quotation(request)
    assert first == second
    assert backend.quotation_for_origin(origin) == first
    assert first not in {order.order_id for order in backend.past_orders(customer.id, 200)}


def test_a_draft_is_listed_amended_and_cancelled_never_a_confirmed_order(backend) -> None:
    customer = backend.find_customer("contact@bains-and-co.example")
    request = QuotationRequest(
        origin=f"OrderDesk {TEST_TENANT}-{uuid4()}",
        customer_id=customer.id,
        client_ref="CONTRACT-AMEND",
        lines=[QuotationLine(code="PF60375", quantity=1, unit_price=175.0)],
    )
    quotation_id = backend.create_draft_quotation(request)

    listed = backend.client_orders(customer.id, 50)
    assert (listed[0].order_id, listed[0].state) == (quotation_id, "draft")
    confirmed = next(order for order in listed if order.client_ref == "BC-2187")  # seeded SO-2291
    assert confirmed.state == "confirmed"

    backend.update_draft_quotation(quotation_id, customer.id, [QuotationLine(code="PF60376", quantity=3)])
    amended = backend.get_client_order(customer.id, quotation_id)
    assert [(line.code, line.quantity) for line in amended.lines] == [("PF60376", 3)]

    with pytest.raises(NotADraft):
        backend.cancel_draft_quotation(confirmed.order_id, customer.id)
    backend.cancel_draft_quotation(quotation_id, customer.id)
    assert backend.get_client_order(customer.id, quotation_id).state == "cancelled"
    with pytest.raises(NotADraft):
        backend.update_draft_quotation(quotation_id, customer.id, [QuotationLine(code="PF60376", quantity=1)])
