"""Row-Level Security (migration 0015): a scoped connection sees, changes and adds only its own tenant's rows,
even with queries that "forget" the tenant_id filter, which is exactly the bug RLS is there to catch."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from orderdesk.db import tenants
from orderdesk.db.connection import connect
from orderdesk.db.tenant_scope import scope_to_tenant
from orderdesk.intake.service import ingest_email
from orderdesk.storage import LocalStorage
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT, fixture_bytes

pytestmark = pytest.mark.integration

TENANT_TABLES_WITHOUT_RLS_ON_PURPOSE: set[str] = set()


@pytest.fixture
def two_sandboxes(conn: psycopg.Connection, storage: LocalStorage) -> dict[int, int]:
    """Each test tenant gets a tenants row and one email (written by the owner role, like intake does)."""
    expires = datetime.now(UTC) + timedelta(hours=1)
    email_ids = {}
    for tenant_id in (TEST_TENANT, OTHER_TEST_TENANT):
        tenants.create(conn, "rls test", "rivalia", expires, tenant_id)
        result = ingest_email(conn, storage, tenant_id, fixture_bytes("02_garage_dubois_order_no_po.eml"))
        assert result.email_id is not None
        email_ids[tenant_id] = result.email_id
    return email_ids


@pytest.fixture
def scoped(database_url: str) -> Iterator[psycopg.Connection]:
    connection = connect(database_url)
    scope_to_tenant(connection, TEST_TENANT)
    yield connection
    connection.close()


def test_every_table_with_a_tenant_id_has_row_level_security(conn: psycopg.Connection) -> None:
    rows = conn.execute(
        """
        SELECT c.relname, c.relrowsecurity, count(p.polname)
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
        LEFT JOIN pg_policy p ON p.polrelid = c.oid
        WHERE c.relkind = 'r'
          AND EXISTS (SELECT 1 FROM information_schema.columns col
                      WHERE col.table_schema = 'public' AND col.table_name = c.relname
                        AND col.column_name = 'tenant_id')
        GROUP BY c.relname, c.relrowsecurity
        """
    ).fetchall()

    unprotected = [name for name, enabled, policies in rows if not (enabled and policies)]
    assert rows, "no tenant tables found"
    assert set(unprotected) == TENANT_TABLES_WITHOUT_RLS_ON_PURPOSE, (
        "a new table with tenant_id needs a policy and a grant (see migration 0015)"
    )


def test_an_unfiltered_query_sees_only_its_own_tenant(two_sandboxes: dict, scoped: psycopg.Connection) -> None:
    assert scoped.execute("SELECT DISTINCT tenant_id FROM emails").fetchall() == [(TEST_TENANT,)]
    assert scoped.execute("SELECT DISTINCT tenant_id FROM jobs").fetchall() == [(TEST_TENANT,)]
    assert scoped.execute("SELECT id FROM tenants").fetchall() == [(TEST_TENANT,)]
    other_email = two_sandboxes[OTHER_TEST_TENANT]
    assert scoped.execute("SELECT 1 FROM emails WHERE id = %s", (other_email,)).fetchall() == []


def test_an_unfiltered_update_or_delete_cannot_touch_another_tenant(
    two_sandboxes: dict, scoped: psycopg.Connection, conn: psycopg.Connection
) -> None:
    scoped.execute("UPDATE jobs SET last_error = 'scoped'")
    scoped.execute("DELETE FROM emails")

    remaining = conn.execute(
        "SELECT tenant_id FROM emails WHERE tenant_id = ANY(%s) ORDER BY tenant_id", ([TEST_TENANT, OTHER_TEST_TENANT],)
    ).fetchall()
    assert remaining == [(OTHER_TEST_TENANT,)]
    other_job = conn.execute("SELECT last_error FROM jobs WHERE tenant_id = %s", (OTHER_TEST_TENANT,)).fetchone()
    assert other_job == (None,)


def test_rows_for_another_tenant_cannot_be_added(two_sandboxes: dict, scoped: psycopg.Connection) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        scoped.execute(
            "INSERT INTO demo_customers (tenant_id, customer_id, name, email) VALUES (%s, 1, 'x', 'x@example')",
            (OTHER_TEST_TENANT,),
        )


def test_quotation_lines_follow_their_quotation(conn: psycopg.Connection, scoped: psycopg.Connection) -> None:
    other = conn.execute(
        "INSERT INTO demo_quotations (tenant_id, origin, customer_id, state) VALUES (%s, 'rls', 1, 'draft') "
        "RETURNING id",
        (OTHER_TEST_TENANT,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO demo_quotation_lines (quotation_id, position, code, quantity) VALUES (%s, 0, 'X', 1)", (other,)
    )

    assert scoped.execute("SELECT 1 FROM demo_quotation_lines WHERE quotation_id = %s", (other,)).fetchall() == []
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        scoped.execute(
            "INSERT INTO demo_quotation_lines (quotation_id, position, code, quantity) VALUES (%s, 1, 'Y', 1)",
            (other,),
        )


def test_a_visitor_session_without_a_tenant_sees_nothing(two_sandboxes: dict, database_url: str) -> None:
    with connect(database_url) as connection:
        connection.execute("SET ROLE orderdesk_visitor")  # role switched, but app.tenant_id never set

        assert connection.execute("SELECT count(*) FROM emails").fetchone() == (0,)


@pytest.mark.parametrize("table", ["schema_migrations", "checkpoints"])
def test_the_visitor_role_cannot_read_internal_tables(scoped: psycopg.Connection, table: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        scoped.execute(f"SELECT 1 FROM {table} LIMIT 1")


def test_the_visitor_role_cannot_bypass_rls(scoped: psycopg.Connection) -> None:
    flags = scoped.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone()

    assert scoped.execute("SELECT current_user").fetchone() == ("orderdesk_visitor",)
    assert flags == (False, False)
