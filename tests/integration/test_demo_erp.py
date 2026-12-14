import psycopg
import pytest

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.db.demo_erp import PostgresDemoErp, seed_catalogue
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.domain.quotation import QuotationLine, QuotationRequest, orderdesk_origin
from orderdesk.profiles.demo_catalogue import DEMO_CUSTOMERS, DEMO_PAST_ORDERS, DEMO_PRODUCTS
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT

pytestmark = pytest.mark.integration


def test_seed_is_idempotent(conn: psycopg.Connection) -> None:
    first = seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    second = seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    assert first.orders > 0
    assert second.orders == 0


def test_tenants_do_not_see_each_others_catalogue(conn: psycopg.Connection) -> None:
    seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    test_erp = PostgresDemoErp(conn, TEST_TENANT)
    other_erp = PostgresDemoErp(conn, OTHER_TEST_TENANT)
    assert test_erp.product_count() > 0
    assert other_erp.product_count() == 0


def test_product_count(conn: psycopg.Connection) -> None:
    seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    assert PostgresDemoErp(conn, TEST_TENANT).product_count() == len(DEMO_PRODUCTS)


def test_search_scores_equal_memory_for_many_queries(conn: psycopg.Connection) -> None:
    seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    postgres = PostgresDemoErp(conn, TEST_TENANT)
    memory = MemoryCatalogue(DEMO_PRODUCTS, DEMO_CUSTOMERS, past_orders=DEMO_PAST_ORDERS)
    queries = [
        "mitigeur lavabo profilo noir mat",
        "colonne douche thermostatique chrome",
        "cartouche ceramique 35",
        "flexible inox",
        "inverseur 3 voies",
        "douchette ronde noir",
    ]
    for query in queries:
        pg = [(item.product.code, item.score) for item in postgres.search(query, 5)]
        mem = [(item.product.code, item.score) for item in memory.search(query, 5)]
        assert pg == mem


def test_client_orders_list_drafts_and_confirmed_orders_like_memory(conn: psycopg.Connection) -> None:
    seed_catalogue(conn, TEST_TENANT, DEMO_PRODUCTS, DEMO_CUSTOMERS, DEMO_PAST_ORDERS)
    postgres = PostgresDemoErp(conn, TEST_TENANT)
    memory = MemoryCatalogue(DEMO_PRODUCTS, DEMO_CUSTOMERS, past_orders=DEMO_PAST_ORDERS)
    request = QuotationRequest(
        origin=orderdesk_origin(TEST_TENANT, 301),
        customer_id=2,
        client_ref="BC-3000",
        lines=[QuotationLine(code="PF60376", quantity=2, unit_price=175.0)],
    )
    drafts = PostgresDrafts(conn, TEST_TENANT)
    quotation_id = drafts.create_draft_quotation(request)
    memory.create_draft_quotation(request)

    def shape(orders):  # dates aside: a draft is dated by the database clock in one, the local one in the other
        return [
            (o.state, o.client_ref, [(line.code, line.name, line.finish, line.quantity) for line in o.lines])
            for o in orders
        ]

    from_postgres = postgres.client_orders(2, 10)
    assert shape(from_postgres) == shape(memory.client_orders(2, 10))
    assert [o.order_id for o in from_postgres] == [quotation_id, "SO-2291", "SO-2204"]
    assert postgres.get_client_order(2, quotation_id).lines[0].finish == "noir brossé"
    assert postgres.get_client_order(1, quotation_id) is None  # another customer's draft
    assert postgres.get_client_order(2, "so 2291").state == "confirmed"

    drafts.cancel_draft_quotation(quotation_id, 2)
    assert postgres.get_client_order(2, quotation_id).state == "cancelled"
