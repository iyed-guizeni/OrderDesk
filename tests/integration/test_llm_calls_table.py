"""The llm_calls table: the recorder's rows, their 90-day retention, and llm_call events."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from orderdesk.db import events, llm_calls
from orderdesk.intake.service import ingest_email
from orderdesk.llm.client import LlmCall
from orderdesk.observability.ids import bind_ids
from orderdesk.observability.llm_calls import make_llm_call_recorder
from orderdesk.storage import LocalStorage
from tests.integration.helpers import TEST_TENANT, fixture_bytes
from tests.integration.test_worker_graph import FIXTURE_NAME

pytestmark = pytest.mark.integration

CALL = LlmCall("classify", "nvidia", "nvidia/nemotron-3.5", True, 1, False, 1420, 812, 64, "3f9a0c1d2e4b")


@pytest.fixture
def calls(conn: psycopg.Connection):
    conn.execute("DELETE FROM llm_calls WHERE tenant_id = %s", (TEST_TENANT,))
    yield conn
    conn.execute("DELETE FROM llm_calls WHERE tenant_id = %s", (TEST_TENANT,))


def test_the_recorder_stores_a_call_with_the_ids_of_the_scope(calls: psycopg.Connection, database_url: str) -> None:
    with bind_ids(tenant_id=TEST_TENANT, email_id=340):
        make_llm_call_recorder(database_url)(CALL)

    row = calls.execute(
        "SELECT email_id, task, provider, model, ok, attempts, fallback, ms, tokens_in, tokens_out, prompt_sha "
        "FROM llm_calls WHERE tenant_id = %s",
        (TEST_TENANT,),
    ).fetchone()
    assert row == (340, "classify", "nvidia", "nvidia/nemotron-3.5", True, 1, False, 1420, 812, 64, "3f9a0c1d2e4b")


def test_calls_older_than_90_days_are_deleted(calls: psycopg.Connection) -> None:
    llm_calls.insert(calls, CALL, TEST_TENANT, 1)
    llm_calls.insert(calls, CALL, TEST_TENANT, 2)
    calls.execute("UPDATE llm_calls SET created_at = now() - interval '91 days' WHERE email_id = 1")

    llm_calls.delete_old(calls, datetime.now(UTC))

    left = calls.execute("SELECT email_id FROM llm_calls WHERE tenant_id = %s", (TEST_TENANT,)).fetchall()
    assert left == [(2,)]


def test_a_call_row_outlives_its_sandbox_rows(calls: psycopg.Connection) -> None:
    llm_calls.insert(calls, CALL, TEST_TENANT, 1)
    calls.execute("DELETE FROM emails WHERE tenant_id = %s", (TEST_TENANT,))

    assert calls.execute("SELECT count(*) FROM llm_calls WHERE tenant_id = %s", (TEST_TENANT,)).fetchone() == (1,)
    assert llm_calls.delete_old(calls, datetime.now(UTC) - timedelta(days=1)) >= 0


def test_the_events_table_accepts_llm_call_events(conn: psycopg.Connection, storage: LocalStorage) -> None:
    email_id = ingest_email(conn, storage, TEST_TENANT, fixture_bytes(FIXTURE_NAME)).email_id
    assert email_id is not None

    assert events.append(conn, TEST_TENANT, email_id, "llm_call", "classification", {"provider": "nvidia"}, 1420) == 1
