"""Demo protection against real Postgres: daily counters, expired sandboxes, the worker and the shared LLM budget."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest

from orderdesk.db import tenants, usage
from orderdesk.intake.service import ingest_email
from orderdesk.jobs.queue import PROCESS_EMAIL, claim
from orderdesk.jobs.worker import run_one
from orderdesk.llm.client import DailyLimitReached
from orderdesk.services.quotas import GLOBAL_KEY, make_llm_budget, next_utc_midnight
from orderdesk.storage import LocalStorage
from tests.integration.helpers import TEST_TENANT, fixture_bytes

pytestmark = pytest.mark.integration

PAST_DAY = date(2001, 1, 1)  # far from today: the tests never touch the live demo's counters
KEY = "quota-test"


@pytest.fixture
def counters(conn: psycopg.Connection) -> Iterator[psycopg.Connection]:
    clean = "DELETE FROM usage_counters WHERE day <= %s"
    conn.execute(clean, (PAST_DAY + timedelta(days=1),))
    yield conn
    conn.execute(clean, (PAST_DAY + timedelta(days=1),))


def test_take_counts_up_to_the_limit_then_refuses(counters: psycopg.Connection) -> None:
    results = [usage.take(counters, "emails_per_sandbox", KEY, 2, PAST_DAY) for _ in range(4)]

    assert results == [True, True, False, False]
    assert usage.used(counters, "emails_per_sandbox", KEY, PAST_DAY) == 2  # refusals are not counted


def test_each_day_and_each_key_has_its_own_counter(counters: psycopg.Connection) -> None:
    next_day = PAST_DAY + timedelta(days=1)
    assert usage.take(counters, "emails_per_sandbox", KEY, 1, PAST_DAY)

    assert usage.take(counters, "emails_per_sandbox", KEY, 1, next_day)
    assert usage.take(counters, "emails_per_sandbox", "another", 1, PAST_DAY)
    assert not usage.take(counters, "emails_per_sandbox", KEY, 1, PAST_DAY)


def test_a_zero_limit_refuses_everything(counters: psycopg.Connection) -> None:
    assert usage.take(counters, "llm_calls", KEY, 0, PAST_DAY) is False
    assert usage.used(counters, "llm_calls", KEY, PAST_DAY) == 0


def test_old_counters_are_deleted(counters: psycopg.Connection) -> None:
    usage.take(counters, "sandboxes_per_ip", KEY, 3, PAST_DAY)

    assert usage.delete_old(counters, datetime(2001, 1, 5, tzinfo=UTC)) >= 1
    assert usage.used(counters, "sandboxes_per_ip", KEY, PAST_DAY) == 0


def test_the_llm_budget_is_shared_through_the_database(counters: psycopg.Connection, database_url: str) -> None:
    clock = lambda: datetime(2001, 1, 1, 12, tzinfo=UTC)  # noqa: E731
    api_process = make_llm_budget(database_url, 2, clock)
    worker_process = make_llm_budget(database_url, 2, clock)

    assert [api_process(), worker_process(), api_process()] == [True, True, False]
    assert usage.used(counters, "llm_calls", GLOBAL_KEY, PAST_DAY) == 2


def _pending_job(conn: psycopg.Connection, storage: LocalStorage, expires_in: timedelta) -> int:
    tenants.create(conn, "quota test", "rivalia", datetime.now(UTC) + expires_in, TEST_TENANT)
    result = ingest_email(conn, storage, TEST_TENANT, fixture_bytes("02_garage_dubois_order_no_po.eml"))
    assert result.email_id is not None
    return result.email_id


def test_the_worker_skips_jobs_of_expired_sandboxes(conn: psycopg.Connection, storage: LocalStorage) -> None:
    _pending_job(conn, storage, expires_in=-timedelta(minutes=1))

    assert claim(conn, "worker-A", tenant_ids=[TEST_TENANT]) is None

    conn.execute("UPDATE tenants SET expires_at = now() + interval '1 hour' WHERE id = %s", (TEST_TENANT,))
    assert claim(conn, "worker-A", tenant_ids=[TEST_TENANT]) is not None


def test_the_daily_llm_limit_postpones_the_job_without_using_an_attempt(
    conn: psycopg.Connection, storage: LocalStorage
) -> None:
    _pending_job(conn, storage, expires_in=timedelta(hours=1))

    def out_of_budget(_conn, _job) -> None:
        raise DailyLimitReached()

    before = datetime.now(UTC)
    assert run_one(conn, "worker-A", {PROCESS_EMAIL: out_of_budget}, [TEST_TENANT]) is True

    status, attempts, available_at, error = conn.execute(
        "SELECT status, attempts, available_at, last_error FROM jobs WHERE tenant_id = %s", (TEST_TENANT,)
    ).fetchone()
    assert (status, attempts) == ("pending", 0)
    assert available_at == next_utc_midnight(before)
    assert "daily LLM limit" in error
