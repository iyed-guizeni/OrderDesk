"""Integration tests for the Postgres checkpoint, graph worker and review hand-off."""

import json
from datetime import date
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.db import review_outcomes
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.db.email_workflows import get as get_workflow
from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.domain.catalogue import Customer, Product
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo, RequestedDate
from orderdesk.evals_export import write_candidates
from orderdesk.feedback import make_send_feedback
from orderdesk.intake.parser import parse_email
from orderdesk.intake.service import ingest_email
from orderdesk.jobs.queue import PROCESS_EMAIL, SEND_FEEDBACK, Job, enqueue
from orderdesk.jobs.worker import HANDLERS, make_process_email, run_until_empty
from orderdesk.services.review import pending_draft, submit_review
from orderdesk.storage import LocalStorage
from orderdesk.workflow.graph import build_graph
from tests.fakes import FakeLLM
from tests.integration.helpers import TEST_TENANT, fixture_bytes

pytestmark = pytest.mark.integration

FIXTURE_NAME = "02_garage_dubois_order_no_po.eml"
PRODUCT = Product(code="TEST-1", name="Test product", family="Test", list_price=12.25)
PROFILE = "Synthetic integration-test business."


class NoAgent:
    def bind_tools(self, tools):
        raise AssertionError("the agent must not run in this integration test")


class RaisingResumeGraph:
    """The real graph for reading the state, but every invoke raises: a crash during the resume."""

    def __init__(self, graph) -> None:
        self.graph = graph

    def get_state(self, config):
        return self.graph.get_state(config)

    def invoke(self, *args, **kwargs):
        raise RuntimeError("resume failed")


class FakeFeedback:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send(self, **kwargs) -> None:
        self.calls.append(kwargs)


class FailingOnceWriter:
    def __init__(self, delegate) -> None:
        self.delegate = delegate
        self.failed = False

    def create_draft_quotation(self, request):
        if not self.failed:
            self.failed = True
            raise RuntimeError("synthetic draft write failure")
        return self.delegate.create_draft_quotation(request)


class NeverInvokedGraph:
    def __init__(self) -> None:
        self.calls = 0

    def invoke(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("graph must not be invoked")


def _catalogue() -> tuple[MemoryCatalogue, str]:
    parsed = parse_email(fixture_bytes(FIXTURE_NAME))
    customer = Customer(id=51, name="Synthetic test customer")
    return MemoryCatalogue([PRODUCT], {parsed.from_address: customer}), parsed.from_address


def _graph(
    catalogue: MemoryCatalogue,
    storage: LocalStorage,
    saver: PostgresSaver,
    label: str = "new_order",
    extracted: ExtractedOrder | None = None,
    classify_llm: FakeLLM | None = None,
):
    classifier = classify_llm or FakeLLM(
        EmailClassification(evidence="synthetic order", label=label, confidence="high")
    )
    extract = FakeLLM(extracted or _order_with_product())
    return build_graph(
        classifier,
        extract,
        FakeLLM(None),
        NoAgent(),
        PROFILE,
        storage,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=saver,
    ), classifier, extract


def _order_with_product() -> ExtractedOrder:
    return ExtractedOrder(
        requested_date=RequestedDate(text="2026-12-01", value=date(2026, 12, 1)),
        lines=[
            ExtractedLine(
                raw_text="1 test product",
                quantity=1,
                unit="piece",
                product=ProductInfo(kind="named", code_as_written=PRODUCT.code),
            )
        ],
    )


def _ingest(conn: psycopg.Connection, storage: LocalStorage) -> int:
    result = ingest_email(conn, storage, TEST_TENANT, fixture_bytes(FIXTURE_NAME))
    assert result.email_id is not None
    return result.email_id


def _close(saver: PostgresSaver) -> None:
    saver.conn.close()


def _start_worker_graph(
    conn: psycopg.Connection,
    database_url: str,
    storage: LocalStorage,
    label: str = "new_order",
    extracted: ExtractedOrder | None = None,
):
    email_id = _ingest(conn, storage)
    catalogue, _ = _catalogue()
    saver = open_checkpointer(database_url)
    graph, classifier, extract = _graph(catalogue, storage, saver, label, extracted)
    handlers = {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)}
    run_until_empty(conn, "integration-worker", handlers, [TEST_TENANT])
    return email_id, catalogue, saver, graph, classifier, extract


def test_worker_pauses_new_order_with_trace_and_completes_job(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, _, saver, _, _, _ = _start_worker_graph(conn, database_url, storage)
    try:
        run = get_workflow(conn, TEST_TENANT, email_id)
        job = conn.execute("SELECT status FROM jobs WHERE tenant_id = %s AND email_id = %s",
                           (TEST_TENANT, email_id)).fetchone()
        assert run is not None
        assert run.status == "waiting_review"
        assert isinstance(run.trace_id, UUID)
        assert job == ("done",)
    finally:
        _close(saver)


def test_worker_finishes_other_label_and_keeps_its_trace(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, _, saver, _, _, _ = _start_worker_graph(conn, database_url, storage, label="other")
    try:
        run = get_workflow(conn, TEST_TENANT, email_id)
        assert run is not None
        assert run.status == "finished"
        assert isinstance(run.trace_id, UUID)  # every run keeps its trace, not only the reviewed ones
    finally:
        _close(saver)


def test_redelivered_waiting_job_does_not_run_llms_again(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, _, saver, graph, classifier, extract = _start_worker_graph(conn, database_url, storage)
    try:
        calls_before = (len(classifier.calls), len(extract.calls))
        enqueue(conn, TEST_TENANT, email_id)
        # The unique email/kind job constraint keeps one row; reset it to model queue redelivery.
        conn.execute(
            """
            UPDATE jobs SET status = 'pending', finished_at = NULL, available_at = now()
            WHERE tenant_id = %s AND email_id = %s
            """,
            (TEST_TENANT, email_id),
        )
        run_until_empty(
            conn,
            "redelivery-worker",
            {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)},
            [TEST_TENANT],
        )

        assert (len(classifier.calls), len(extract.calls)) == calls_before
        assert get_workflow(conn, TEST_TENANT, email_id).status == "waiting_review"
    finally:
        _close(saver)


def test_graph_failure_keeps_workflow_running_and_fails_job(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id = _ingest(conn, storage)
    catalogue, _ = _catalogue()
    saver = open_checkpointer(database_url)
    graph, _, _ = _graph(
        catalogue,
        storage,
        saver,
        classify_llm=FakeLLM(RuntimeError("synthetic model failure")),
    )
    try:
        run_until_empty(conn, "failing-worker", {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)}, [TEST_TENANT])
        run = get_workflow(conn, TEST_TENANT, email_id)
        job = conn.execute("SELECT status FROM jobs WHERE tenant_id = %s AND email_id = %s",
                           (TEST_TENANT, email_id)).fetchone()
        assert run is not None and run.status == "running"
        assert job == ("pending",)
    finally:
        _close(saver)


def test_postgres_checkpoint_resumes_from_a_second_graph(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, catalogue, worker_saver, _, _, _ = _start_worker_graph(conn, database_url, storage)
    reviewer_saver = open_checkpointer(database_url)
    try:
        reviewer_graph, _, _ = _graph(catalogue, storage, reviewer_saver)
        run = get_workflow(conn, TEST_TENANT, email_id)
        assert run is not None
        pending = pending_draft(reviewer_graph, conn, TEST_TENANT, email_id)
        assert pending is not None
        draft, errors = pending
        assert errors == []

        result = submit_review(
            reviewer_graph,
            conn,
            TEST_TENANT,
            email_id,
            {"action": "approve", "reviewer": "integration-reviewer"},
        )

        assert result.outcome == "approved"
        snapshot = reviewer_graph.get_state({"configurable": {"thread_id": run.thread_id}})
        assert snapshot.values["approved_order"] == draft
        assert snapshot.values["extracted_order"].requested_date.value == date(2026, 12, 1)
        updated = get_workflow(conn, TEST_TENANT, email_id)
        assert updated is not None and updated.status == "approved"
        assert updated.erp_quotation_id is not None
        assert conn.execute(
            "SELECT status FROM jobs WHERE tenant_id = %s AND email_id = %s",
            (TEST_TENANT, email_id),
        ).fetchone() == ("done",)
    finally:
        _close(worker_saver)
        _close(reviewer_saver)


def test_review_outcome_and_feedback_job_are_saved(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str, tmp_path: Path
) -> None:
    email_id, catalogue, worker_saver, _, _, _ = _start_worker_graph(conn, database_url, storage)
    reviewer_saver = open_checkpointer(database_url)
    try:
        reviewer_graph, _, _ = _graph(catalogue, storage, reviewer_saver)
        result = submit_review(
            reviewer_graph,
            conn,
            TEST_TENANT,
            email_id,
            {
                "action": "approve",
                "reviewer": "integration-reviewer",
                "changes": [{"line_index": 0, "quantity": 3}],
            },
        )
        assert result.outcome == "approved"

        stored = review_outcomes.get(conn, TEST_TENANT, email_id)
        assert stored is not None
        assert stored.outcome == "corrected"
        assert stored.lines[0].kind == "quantity_changed"
        assert stored.trace_id == get_workflow(conn, TEST_TENANT, email_id).trace_id
        assert conn.execute(
            "SELECT kind, status FROM jobs WHERE tenant_id = %s AND email_id = %s AND kind = %s",
            (TEST_TENANT, email_id, SEND_FEEDBACK),
        ).fetchone() == (SEND_FEEDBACK, "pending")

        fake = FakeFeedback()
        handler = make_send_feedback(fake)
        job = conn.execute(
            "SELECT id, attempts FROM jobs WHERE tenant_id = %s AND email_id = %s AND kind = %s",
            (TEST_TENANT, email_id, SEND_FEEDBACK),
        ).fetchone()
        handler(conn, Job(job[0], TEST_TENANT, email_id, SEND_FEEDBACK, job[1]))
        assert [call["key"] for call in fake.calls] == ["review_outcome", "line_changes"]
        assert all(call["trace_id"] == stored.trace_id for call in fake.calls)

        first_ids = [call["feedback_id"] for call in fake.calls]
        fake.calls.clear()
        handler(conn, Job(job[0], TEST_TENANT, email_id, SEND_FEEDBACK, job[1] + 1))  # a retried job
        assert [call["feedback_id"] for call in fake.calls] == first_ids

        target = tmp_path / "candidates.jsonl"
        assert write_candidates(conn, TEST_TENANT, target) == 1
        case = json.loads(target.read_text(encoding="utf-8"))
        assert case["id"] == f"review-{email_id}"
        assert case["expected"]["lines"] == [{"code": stored.lines[0].final_code}]
    finally:
        _close(worker_saver)
        _close(reviewer_saver)


def _feedback_job_status(conn: psycopg.Connection, email_id: int) -> str | None:
    row = conn.execute(
        "SELECT status FROM jobs WHERE tenant_id = %s AND email_id = %s AND kind = %s",
        (TEST_TENANT, email_id, SEND_FEEDBACK),
    ).fetchone()
    return None if row is None else row[0]


def test_reject_does_not_write_a_quotation(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, catalogue, worker_saver, _, _, _ = _start_worker_graph(conn, database_url, storage)
    reviewer_saver = open_checkpointer(database_url)
    try:
        reviewer_graph, _, _ = _graph(catalogue, storage, reviewer_saver)
        result = submit_review(
            reviewer_graph, conn, TEST_TENANT, email_id, {"action": "reject", "reviewer": "integration-reviewer"}
        )
        updated = get_workflow(conn, TEST_TENANT, email_id)

        assert result.outcome == "rejected"
        assert updated is not None and updated.status == "rejected"
        assert updated.erp_quotation_id is None
        assert catalogue.draft_quotations == {}
        stored = review_outcomes.get(conn, TEST_TENANT, email_id)
        assert stored is not None and stored.outcome == "rejected" and stored.lines == []
        assert _feedback_job_status(conn, email_id) == "pending"
    finally:
        _close(worker_saver)
        _close(reviewer_saver)


def test_refused_review_can_be_corrected_in_a_later_submission(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    order = ExtractedOrder(lines=[
        _order_with_product().lines[0],
        ExtractedLine(raw_text="another item", quantity=1, product=ProductInfo(kind="missing")),
    ])
    email_id, catalogue, worker_saver, _, _, _ = _start_worker_graph(
        conn, database_url, storage, extracted=order
    )
    reviewer_saver = open_checkpointer(database_url)
    try:
        reviewer_graph, _, _ = _graph(catalogue, storage, reviewer_saver)
        refused = submit_review(
            reviewer_graph, conn, TEST_TENANT, email_id, {"action": "approve", "reviewer": "reviewer"}
        )
        assert refused.outcome == "asked_again"
        assert refused.errors == ["line 1 has no product: choose one or remove it"]
        assert get_workflow(conn, TEST_TENANT, email_id).status == "waiting_review"

        accepted = submit_review(
            reviewer_graph,
            conn,
            TEST_TENANT,
            email_id,
            {
                "action": "approve",
                "reviewer": "reviewer",
                "changes": [{"line_index": 1, "remove": True}],
            },
        )
        assert accepted.outcome == "approved"
    finally:
        _close(worker_saver)
        _close(reviewer_saver)


def test_review_not_waiting_does_not_invoke_graph(conn: psycopg.Connection, storage: LocalStorage) -> None:
    email_id = _ingest(conn, storage)
    graph = NeverInvokedGraph()

    result = submit_review(graph, conn, TEST_TENANT, email_id, {"action": "approve"})

    assert result.outcome == "not_waiting"
    assert graph.calls == 0


def test_crash_between_pause_and_status_save_recovers_without_llms(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, _, saver, graph, classifier, extract = _start_worker_graph(conn, database_url, storage)
    try:
        first = get_workflow(conn, TEST_TENANT, email_id)
        assert first is not None and first.trace_id is not None
        trace_id = first.trace_id
        conn.execute(
            "UPDATE email_workflows SET status = 'running' WHERE tenant_id = %s AND email_id = %s",
            (TEST_TENANT, email_id),
        )
        conn.execute(
            """
            UPDATE jobs SET status = 'pending', finished_at = NULL, available_at = now()
            WHERE tenant_id = %s AND email_id = %s
            """,
            (TEST_TENANT, email_id),
        )

        calls_before = (len(classifier.calls), len(extract.calls))
        run_until_empty(
            conn,
            "crash-recovery-worker",
            {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)},
            [TEST_TENANT],
        )

        recovered = get_workflow(conn, TEST_TENANT, email_id)
        assert recovered is not None and recovered.status == "waiting_review"
        assert recovered.trace_id == trace_id
        assert (len(classifier.calls), len(extract.calls)) == calls_before
    finally:
        _close(saver)


def test_resume_after_write_failure_finishes_earlier_approval(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, catalogue, worker_saver, _, _, _ = _start_worker_graph(conn, database_url, storage)
    reviewer_saver = open_checkpointer(database_url)
    adapter_conn = connect(database_url)
    try:
        drafts = PostgresDrafts(adapter_conn, TEST_TENANT)
        failing_drafts = FailingOnceWriter(drafts)
        synonyms = PostgresSynonyms(adapter_conn, TEST_TENANT)
        reviewer_graph = build_graph(
            FakeLLM(EmailClassification(evidence="synthetic order", label="new_order", confidence="high")),
            FakeLLM(_order_with_product()),
            FakeLLM(None),
            NoAgent(),
            PROFILE,
            storage,
            catalogue,
            catalogue,
            catalogue,
            failing_drafts,
            synonyms,
            checkpointer=reviewer_saver,
        )

        with pytest.raises(RuntimeError, match="synthetic draft write failure"):
            submit_review(
                reviewer_graph,
                conn,
                TEST_TENANT,
                email_id,
                {"action": "approve", "reviewer": "integration-reviewer"},
            )
        assert get_workflow(conn, TEST_TENANT, email_id).status == "waiting_review"

        result = submit_review(
            reviewer_graph,
            conn,
            TEST_TENANT,
            email_id,
            {"action": "reject", "reviewer": "ignored-reviewer"},
        )
        assert result.outcome == "approved"
        assert result.finished_earlier_decision is True
        stored = review_outcomes.get(conn, TEST_TENANT, email_id)
        assert stored is not None and stored.outcome == "approved_unchanged"
        assert stored.reviewer == "integration-reviewer"  # the earlier decision's reviewer, not "ignored-reviewer"

        run = get_workflow(conn, TEST_TENANT, email_id)
        assert run is not None and run.erp_quotation_id is not None
        line_count = conn.execute(
            """
            SELECT count(*) FROM demo_quotation_lines
            WHERE quotation_id IN (
                SELECT id FROM demo_quotations
                WHERE tenant_id = %s AND origin = %s
            )
            """,
            (TEST_TENANT, f"OrderDesk {TEST_TENANT}-{email_id}"),
        ).fetchone()
        assert line_count == (1,)
    finally:
        adapter_conn.close()
        _close(worker_saver)
        _close(reviewer_saver)


def test_resume_error_restores_waiting_status_and_propagates(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    email_id, _, saver, graph, _, _ = _start_worker_graph(conn, database_url, storage)
    try:
        with pytest.raises(RuntimeError, match="resume failed"):
            submit_review(RaisingResumeGraph(graph), conn, TEST_TENANT, email_id, {"action": "approve"})
        run = get_workflow(conn, TEST_TENANT, email_id)
        assert run is not None and run.status == "waiting_review"
    finally:
        _close(saver)


# --- The worker and the reviewer share drafts and synonyms through Postgres (batch 4) ---

NAMED_WORDS = "test product"  # matches PRODUCT by search, and is what the learn node stores


def _named_order() -> ExtractedOrder:
    """A named line WITHOUT a code: resolved by search the first time, so a synonym is learned on approval."""
    return ExtractedOrder(lines=[
        ExtractedLine(raw_text="1 test product", quantity=1, unit="piece",
                      product=ProductInfo(kind="named", text=NAMED_WORDS)),
    ])


def _ingest_copy(conn: psycopg.Connection, storage: LocalStorage, n: int) -> int:
    """Another email from the same sender: the fixture with a new Message-ID (the original would be a duplicate)."""
    raw = fixture_bytes(FIXTURE_NAME).replace(b"<CAF8x2k3@", f"<copy-{n}-CAF8x2k3@".encode(), 1)
    result = ingest_email(conn, storage, TEST_TENANT, raw)
    assert result.email_id is not None
    return result.email_id


def _pg_graph(catalogue, storage, saver, adapter_conn, choose: FakeLLM):
    """A graph of fakes whose writer and synonyms are NEW Postgres adapter objects (like a new process)."""
    synonyms = PostgresSynonyms(adapter_conn, TEST_TENANT)
    return build_graph(
        FakeLLM(EmailClassification(evidence="synthetic order", label="new_order", confidence="high")),
        FakeLLM(_named_order()),
        choose,
        NoAgent(),
        PROFILE,
        storage,
        catalogue,
        catalogue,
        synonyms,
        PostgresDrafts(adapter_conn, TEST_TENANT),
        synonyms,
        checkpointer=saver,
    )


def _work_and_approve(conn, database_url, storage, catalogue, email_id, connections, savers) -> None:
    """Worker process pauses the email; a separate reviewer process approves it unchanged."""
    worker_conn, reviewer_conn = connect(database_url), connect(database_url)
    worker_saver, reviewer_saver = open_checkpointer(database_url), open_checkpointer(database_url)
    connections += [worker_conn, reviewer_conn]
    savers += [worker_saver, reviewer_saver]

    worker_graph = _pg_graph(catalogue, storage, worker_saver, worker_conn, FakeLLM(None))
    run_until_empty(conn, "pg-worker", {**HANDLERS, PROCESS_EMAIL: make_process_email(worker_graph)}, [TEST_TENANT])
    assert get_workflow(conn, TEST_TENANT, email_id).status == "waiting_review"

    reviewer_graph = _pg_graph(catalogue, storage, reviewer_saver, reviewer_conn, FakeLLM(None))
    result = submit_review(reviewer_graph, conn, TEST_TENANT, email_id, {"action": "approve", "reviewer": "r"})
    assert result.outcome == "approved"


def test_worker_and_reviewer_share_drafts_and_synonyms_through_postgres(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    catalogue, _ = _catalogue()
    connections: list[psycopg.Connection] = []
    savers: list[PostgresSaver] = []
    try:
        email_id = _ingest(conn, storage)
        _work_and_approve(conn, database_url, storage, catalogue, email_id, connections, savers)

        third_conn = connect(database_url)  # a third "process" reads what the reviewer wrote
        connections.append(third_conn)
        run = get_workflow(conn, TEST_TENANT, email_id)
        stored = PostgresDrafts(third_conn, TEST_TENANT).get_quotation(run.erp_quotation_id)
        assert stored is not None
        request, state = stored
        assert state == "draft"
        assert [(line.code, line.quantity) for line in request.lines] == [(PRODUCT.code, 1.0)]
        assert PostgresSynonyms(third_conn, TEST_TENANT).find_alias(51, NAMED_WORDS) == PRODUCT.code
        assert catalogue.draft_quotations == {}  # nothing went to the in-memory catalogue
    finally:
        for connection in connections:
            connection.close()
        for saver in savers:
            _close(saver)


def test_a_learned_synonym_resolves_the_next_email_without_llm(
    conn: psycopg.Connection, storage: LocalStorage, database_url: str
) -> None:
    catalogue, _ = _catalogue()
    connections: list[psycopg.Connection] = []
    savers: list[PostgresSaver] = []
    try:
        first_id = _ingest(conn, storage)
        _work_and_approve(conn, database_url, storage, catalogue, first_id, connections, savers)

        second_id = _ingest_copy(conn, storage, 2)
        next_conn, next_saver = connect(database_url), open_checkpointer(database_url)
        connections.append(next_conn)
        savers.append(next_saver)
        choose = FakeLLM(None)
        graph = _pg_graph(catalogue, storage, next_saver, next_conn, choose)
        run_until_empty(conn, "pg-worker-2", {**HANDLERS, PROCESS_EMAIL: make_process_email(graph)}, [TEST_TENANT])

        run = get_workflow(conn, TEST_TENANT, second_id)
        state = graph.get_state({"configurable": {"thread_id": run.thread_id}}).values
        assert state["resolved_order"].lines[0].method == "alias"
        assert choose.calls == []
    finally:
        for connection in connections:
            connection.close()
        for saver in savers:
            _close(saver)
