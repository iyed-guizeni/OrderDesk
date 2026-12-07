"""The events table: gap-free order per tenant, isolation, cleanup, and the worker's failure event."""

import threading

import psycopg
import pytest

from orderdesk.db import events
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.intake.service import ingest_email
from orderdesk.jobs.queue import PROCESS_EMAIL
from orderdesk.jobs.worker import HANDLERS, make_process_email, run_until_empty
from orderdesk.storage import LocalStorage
from tests.fakes import FakeLLM
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT, fixture_bytes
from tests.integration.test_worker_graph import FIXTURE_NAME, _catalogue, _graph

pytestmark = pytest.mark.integration


def _email(conn: psycopg.Connection, storage: LocalStorage, tenant_id: int) -> int:
    result = ingest_email(conn, storage, tenant_id, fixture_bytes(FIXTURE_NAME))
    assert result.email_id is not None
    return result.email_id


def test_seq_counts_from_one_per_tenant(conn: psycopg.Connection, storage: LocalStorage) -> None:
    mine, theirs = _email(conn, storage, TEST_TENANT), _email(conn, storage, OTHER_TEST_TENANT)

    assert [events.append(conn, TEST_TENANT, mine, "node_started", "classification") for _ in range(3)] == [1, 2, 3]
    assert events.append(conn, OTHER_TEST_TENANT, theirs, "node_started", "classification") == 1


def test_list_after_returns_only_newer_events_of_this_tenant(conn: psycopg.Connection, storage: LocalStorage) -> None:
    mine, theirs = _email(conn, storage, TEST_TENANT), _email(conn, storage, OTHER_TEST_TENANT)
    events.append(conn, TEST_TENANT, mine, "node_started", "classification")
    events.append(conn, TEST_TENANT, mine, "node_finished", "classification", {"label": "new_order"}, 120)
    events.append(conn, OTHER_TEST_TENANT, theirs, "node_started", "classification")

    listed = events.list_after(conn, TEST_TENANT, 1)

    assert [(e.seq, e.type, e.node, e.facts, e.ms) for e in listed] == [
        (2, "node_finished", "classification", {"label": "new_order"}, 120)
    ]


def test_concurrent_writers_get_distinct_gap_free_seqs(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id = _email(conn, storage, TEST_TENANT)
    per_writer = 20

    def write() -> None:
        with connect(database_url) as own:
            for _ in range(per_writer):
                events.append(own, TEST_TENANT, email_id, "tool_call", "resolve_agent")

    writers = [threading.Thread(target=write) for _ in range(4)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()

    seqs = [event.seq for event in events.list_after(conn, TEST_TENANT, 0)]
    assert seqs == list(range(1, 4 * per_writer + 1))


def test_events_are_deleted_with_their_email(conn: psycopg.Connection, storage: LocalStorage) -> None:
    email_id = _email(conn, storage, TEST_TENANT)
    events.append(conn, TEST_TENANT, email_id, "finished")

    conn.execute("DELETE FROM emails WHERE id = %s", (email_id,))

    assert events.list_after(conn, TEST_TENANT, 0) == []


def test_a_failing_job_leaves_node_failed_and_failed_events(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id = _email(conn, storage, TEST_TENANT)
    catalogue, _ = _catalogue()
    saver = open_checkpointer(database_url)
    graph, _, _ = _graph(catalogue, storage, saver, classify_llm=FakeLLM(RuntimeError("synthetic model failure")))
    try:
        run_until_empty(conn, "failing-worker", {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)}, [TEST_TENANT])
    finally:
        saver.conn.close()

    listed = events.list_after(conn, TEST_TENANT, 0)
    assert [(e.type, e.node, e.facts) for e in listed] == [
        ("node_started", "classification", {}),
        ("node_failed", "classification", {}),
        ("failed", None, {"will_retry": True}),
    ]
    assert all(e.email_id == email_id for e in listed)
