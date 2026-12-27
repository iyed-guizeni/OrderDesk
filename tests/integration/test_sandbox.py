from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from orderdesk.db import tenants
from orderdesk.db.demo_erp import PostgresDemoErp
from orderdesk.db.email_workflows import start
from orderdesk.intake.service import ingest_email
from orderdesk.profiles.packs import get_pack
from orderdesk.services.sandbox import (
    build_sample_eml,
    clean_up,
    create_sandbox,
    delete_expired_sandboxes,
    delete_sandbox,
)
from orderdesk.storage import LocalStorage
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT

pytestmark = pytest.mark.integration


class FakeThreadDeleter:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_thread(self, thread_id: str) -> None:
        self.deleted.append(thread_id)


def test_create_sandbox_seeds_the_pack(conn: psycopg.Connection, storage: LocalStorage) -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    pack = get_pack("rivalia")
    tenant = create_sandbox(conn, pack, "Sandbox", now, tenant_id=TEST_TENANT)
    assert tenant.pack == "rivalia"
    assert tenant.expires_at == now + timedelta(hours=24)
    erp = PostgresDemoErp(conn, TEST_TENANT)
    assert erp.product_count() == 16
    customer = erp.find_customer("orders@bathhouse-supply.example")
    assert customer is not None and customer.name == "Bathhouse Supply"


def test_create_sandbox_without_id_gets_an_id_from_1000(conn: psycopg.Connection, storage: LocalStorage) -> None:
    pack = get_pack("rivalia")
    tenant = create_sandbox(conn, pack, "Sandbox", datetime.now(UTC))
    try:
        assert tenant.id >= 1000
    finally:
        delete_sandbox(conn, FakeThreadDeleter(), tenant.id)


def test_delete_sandbox_removes_every_row_and_checkpoint(conn: psycopg.Connection, storage: LocalStorage) -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    pack = get_pack("rivalia")
    tenant = create_sandbox(conn, pack, "Sandbox", now, tenant_id=TEST_TENANT)
    sample = next(item for item in pack.samples if item.key == "fr-order")
    ingested = ingest_email(conn, storage, TEST_TENANT, build_sample_eml(pack, sample, now))
    assert ingested.email_id is not None
    start(conn, TEST_TENANT, ingested.email_id)

    deleter = FakeThreadDeleter()
    delete_sandbox(conn, deleter, tenant.id)

    assert deleter.deleted == [f"tenant-{TEST_TENANT}:email-{ingested.email_id}"]
    assert tenants.get(conn, TEST_TENANT) is None
    for table in (
        "emails",
        "jobs",
        "email_workflows",
        "client_replies",
        "demo_quotations",
        "demo_products",
        "demo_customers",
        "demo_orders",
        "demo_order_lines",
    ):
        row = conn.execute(f"SELECT count(*) FROM {table} WHERE tenant_id = %s", (TEST_TENANT,)).fetchone()
        assert row[0] == 0


def test_delete_sandbox_refuses_non_sandboxes(conn: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="is not a sandbox"):
        delete_sandbox(conn, FakeThreadDeleter(), 123456)

    tenants.create(conn, "Dev", "ondyna", None, tenant_id=TEST_TENANT)
    with pytest.raises(ValueError, match="is not a sandbox"):
        delete_sandbox(conn, FakeThreadDeleter(), TEST_TENANT)


def test_delete_expired_sandboxes_only_deletes_expired(conn: psycopg.Connection) -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    pack = get_pack("rivalia")
    expired = create_sandbox(conn, pack, "Expired", now - timedelta(hours=25), 24, tenant_id=TEST_TENANT)
    future = create_sandbox(conn, pack, "Future", now, 24, tenant_id=OTHER_TEST_TENANT)

    deleted = delete_expired_sandboxes(conn, FakeThreadDeleter(), now)
    assert deleted == [TEST_TENANT]
    assert tenants.get(conn, TEST_TENANT) is None
    assert tenants.get(conn, OTHER_TEST_TENANT) is not None
    assert PostgresDemoErp(conn, OTHER_TEST_TENANT).product_count() == 16
    assert expired.id == TEST_TENANT
    assert future.id == OTHER_TEST_TENANT


def test_clean_up_deletes_expired_sandboxes_and_old_usage_counters(conn: psycopg.Connection) -> None:
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    create_sandbox(conn, get_pack("rivalia"), "Expired", now - timedelta(hours=25), 24, tenant_id=TEST_TENANT)
    conn.execute(
        "INSERT INTO usage_counters (day, scope, key, count) VALUES ('2000-01-01', 'llm_calls', 'cleanup-test', 1)"
    )

    done = clean_up(conn, FakeThreadDeleter(), now)

    assert TEST_TENANT in done.sandboxes
    assert tenants.get(conn, TEST_TENANT) is None
    assert done.old_counters >= 1
    left = conn.execute("SELECT count(*) FROM usage_counters WHERE key = 'cleanup-test'").fetchone()
    assert left == (0,)
