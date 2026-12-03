import psycopg
import pytest

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.db.demo_erp import PostgresDemoErp, seed_catalogue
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
