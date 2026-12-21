import os
from collections.abc import Iterator
from pathlib import Path
from typing import NoReturn

import psycopg
import pytest

from orderdesk.config import load_settings
from orderdesk.db.connection import connect
from orderdesk.storage import LocalStorage
from tests.integration.helpers import TEST_TENANTS

# GitHub Actions (and most CI services) set CI=true. There, a missing database is a broken setup, not a reason to
# skip: a skipped test is reported green, so half the suite could silently stop running.
IN_CI = os.environ.get("CI", "").lower() == "true"


def _database_missing(reason: str) -> NoReturn:
    """Locally: skip (Docker may simply be off). In CI: fail, so the job turns red."""
    if IN_CI:
        pytest.fail(f"{reason} (in CI the database must be there: integration tests may not be skipped)")
    pytest.skip(reason)


def _clean(connection: psycopg.Connection) -> None:
    # Deleting the emails also deletes their attachments and jobs (ON DELETE CASCADE).
    connection.execute("DELETE FROM emails WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute(
        """
        DELETE FROM demo_quotation_lines
        WHERE quotation_id IN (
            SELECT id FROM demo_quotations WHERE tenant_id = ANY(%s)
        )
        """,
        (TEST_TENANTS,),
    )
    connection.execute("DELETE FROM demo_quotations WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM product_synonyms WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM demo_order_lines WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM demo_orders WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM demo_customers WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM demo_products WHERE tenant_id = ANY(%s)", (TEST_TENANTS,))
    connection.execute("DELETE FROM tenants WHERE id = ANY(%s)", (TEST_TENANTS,))


@pytest.fixture
def database_url() -> str:
    try:
        return load_settings().database_url
    except RuntimeError as error:
        _database_missing(f"database not configured: {error}")


@pytest.fixture
def conn(database_url: str) -> Iterator[psycopg.Connection]:
    try:
        connection = connect(database_url)
    except psycopg.OperationalError as error:
        _database_missing(f"database not available: {error}")
    _clean(connection)
    yield connection
    _clean(connection)
    connection.close()


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path)
