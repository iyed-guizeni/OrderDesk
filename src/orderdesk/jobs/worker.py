import logging
import os
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from langgraph.graph.state import CompiledStateGraph
from langsmith import Client

from orderdesk.db import client_replies, events
from orderdesk.db.email_workflows import mark_finished, mark_waiting_review, set_trace_id, start
from orderdesk.domain.handoff import Handoff
from orderdesk.domain.reply import ReplyDraft
from orderdesk.intake.repository import load_email_context
from orderdesk.jobs.queue import DEFAULT_MAX_ATTEMPTS, PROCESS_EMAIL, Job, claim, mark_done, mark_failed, postpone
from orderdesk.llm.client import DailyLimitReached
from orderdesk.observability.ids import add_ids, bind_ids
from orderdesk.services.quotas import next_utc_midnight
from orderdesk.services.review import as_model, pending_interrupt
from orderdesk.tracing import workflow_trace
from orderdesk.workflow.events import stream_graph
from orderdesk.workflow.state import WorkflowState

log = logging.getLogger(__name__)

Handler = Callable[[psycopg.Connection, Job], None]


def process_email(conn: psycopg.Connection, job: Job) -> None:
    """Handle one email. Must be safe to run more than once for the same job."""
    row = conn.execute(
        "SELECT id FROM emails WHERE id = %s AND tenant_id = %s",
        (job.email_id, job.tenant_id),
    ).fetchone()
    if row is None:
        raise LookupError(f"email {job.email_id} not found for tenant {job.tenant_id}")
    log.info("processing tenant %s email %s", job.tenant_id, job.email_id)


HANDLERS: dict[str, Handler] = {PROCESS_EMAIL: process_email}


def record_pause(conn: psycopg.Connection, graph: CompiledStateGraph, config: dict, job: Job, trace_id) -> None:
    """Save which human gate the run waits at. An order waits for review; a quote or a hand-off goes straight to
    the reply gate: its reply waits to be sent and the workflow itself is finished."""
    snapshot = graph.get_state(config)
    pending = pending_interrupt(snapshot)
    if pending is not None and pending.get("kind") == "reply":
        draft = ReplyDraft.model_validate(pending["reply"])
        handoff = as_model(Handoff, snapshot.values.get("handoff"))
        with conn.transaction():
            client_replies.create_waiting(conn, job.tenant_id, job.email_id, draft, handoff)
            mark_finished(conn, job.tenant_id, job.email_id)
        return
    mark_waiting_review(conn, job.tenant_id, job.email_id, trace_id)


def make_process_email(graph: CompiledStateGraph, tracing_client: Client | None = None) -> Handler:
    """Build the production job handler around one graph (every job uses it)."""
    return make_tenant_process_email(lambda _tenant_id: graph, tracing_client)


def make_tenant_process_email(
    graph_for: Callable[[int], CompiledStateGraph],
    tracing_client: Client | None = None,
) -> Handler:
    """Build the production job handler; graph_for(tenant_id) gives the graph bound to the job's tenant."""

    def handle(conn: psycopg.Connection, job: Job) -> None:
        run = start(conn, job.tenant_id, job.email_id)
        if run.status != "running":
            log.info("skipping tenant %s email %s with status %s", job.tenant_id, job.email_id, run.status)
            return

        # A retry starts from the original email; review is the only point before any ERP write.
        email = load_email_context(conn, job.tenant_id, job.email_id)
        graph = graph_for(job.tenant_id)
        config = {
            "configurable": {"thread_id": run.thread_id},
            "run_name": "orderdesk_workflow",
            "metadata": {"tenant_id": job.tenant_id, "email_id": job.email_id, "job_id": job.id},
        }
        snapshot = graph.get_state(config)
        if any(task.interrupts for task in snapshot.tasks):  # paused by an earlier attempt that then crashed
            trace_id = run.trace_id or uuid4()
            set_trace_id(conn, job.tenant_id, job.email_id, trace_id)
            record_pause(conn, graph, config, job, trace_id)
            return

        run_id = uuid4()  # a new run, even on a retry: LangSmith run ids must be unique
        set_trace_id(conn, job.tenant_id, job.email_id, run_id)  # saved first: survives a crash after the pause
        add_ids(trace_id=str(run_id))  # an error report can then open this run in LangSmith
        config["run_id"] = run_id
        config["metadata"] = {**config["metadata"], "trace_id": str(run_id)}
        sink = events.make_sink(conn, job.tenant_id, job.email_id)
        try:
            with workflow_trace(tracing_client):
                paused = stream_graph(graph, WorkflowState(email=email), config, sink)
        except Exception:
            sink("failed", facts={"will_retry": job.attempts < DEFAULT_MAX_ATTEMPTS})
            raise
        if paused:
            record_pause(conn, graph, config, job, run_id)
        else:
            mark_finished(conn, job.tenant_id, job.email_id)

    return handle


def default_worker_name() -> str:
    """Computer name + process id, e.g. 'WIKI-PC-4812': unique for each running worker."""
    return f"{socket.gethostname()}-{os.getpid()}"


def run_one(
    conn: psycopg.Connection,
    worker_name: str,
    handlers: dict[str, Handler] = HANDLERS,
    tenant_ids: list[int] | None = None,
) -> bool:
    """Claim and run one job. Returns False if there was nothing to do."""
    job = claim(conn, worker_name, tenant_ids=tenant_ids)
    if job is None:
        return False
    with bind_ids(tenant_id=job.tenant_id, email_id=job.email_id, job_id=job.id):  # on every report from this job
        _run_job(conn, job, handlers)
    return True


def _run_job(conn: psycopg.Connection, job: Job, handlers: dict[str, Handler]) -> None:
    try:
        handler = handlers.get(job.kind)
        if handler is None:
            raise ValueError(f"no handler for job kind {job.kind!r}")
        handler(conn, job)
    except DailyLimitReached:
        until = next_utc_midnight(datetime.now(UTC))
        postpone(conn, job, until, "the daily LLM limit is reached")
        log.warning("tenant %s email %s postponed until %s (daily LLM limit)", job.tenant_id, job.email_id, until)
    except Exception as error:  # noqa: BLE001 - any failure is recorded on the job, the worker keeps going
        status = mark_failed(conn, job, f"{type(error).__name__}: {error}")
        # A retry is routine (a provider timed out): a warning. No attempt left: an email a person must look at,
        # so an ERROR with its traceback, which the error tracker reports (once per email, not once per attempt).
        level = logging.ERROR if status == "failed" else logging.WARNING
        log.log(
            level,
            "tenant %s email %s failed (attempt %s), status %s (%s)",
            job.tenant_id,
            job.email_id,
            job.attempts,
            status,
            type(error).__name__,
            exc_info=level == logging.ERROR,
        )
    else:
        mark_done(conn, job.id)
        log.info("tenant %s email %s status done", job.tenant_id, job.email_id)


class Every:
    """Runs `task` at most once per `seconds`: the first call runs it, later calls only when the time has come.

    The worker calls `tick()` on each turn of its loop. A Space has no cron, and the worker runs all the time
    anyway, so it does the hourly housekeeping itself. A failing task is logged and retried next time:
    housekeeping must never stop the worker from processing emails.
    """

    def __init__(self, seconds: float, task: Callable[[], None], clock: Callable[[], float] = time.monotonic) -> None:
        self.seconds = seconds
        self.task = task
        self.clock = clock
        self.next_at: float | None = None  # None = never run yet: run on the first tick

    def tick(self) -> None:
        now = self.clock()
        if self.next_at is not None and now < self.next_at:
            return
        self.next_at = now + self.seconds
        try:
            self.task()
        except Exception:
            log.exception("periodic task failed; it will run again in %.0f s", self.seconds)


def run_forever(
    conn: psycopg.Connection,
    worker_name: str,
    poll_seconds: float = 2.0,
    handlers: dict[str, Handler] = HANDLERS,
    tenant_ids: list[int] | None = None,
    chores: list[Every] | None = None,
) -> None:
    """Process jobs until stopped with Ctrl+C. Waits `poll_seconds` when the queue is empty.
    `chores` (e.g. the hourly cleanup) are checked on every turn and run when their time has come."""
    log.info("worker %s started", worker_name)
    try:
        while True:
            for chore in chores or []:
                chore.tick()
            if not run_one(conn, worker_name, handlers, tenant_ids):
                time.sleep(poll_seconds)
    except KeyboardInterrupt:
        log.info("worker %s stopped", worker_name)


def run_until_empty(
    conn: psycopg.Connection,
    worker_name: str,
    handlers: dict[str, Handler] = HANDLERS,
    tenant_ids: list[int] | None = None,
) -> int:
    """Process jobs until none is left. Returns how many were run. Handy for tests and demos.

    A failed job waits for its retry delay, so it may still be pending when this returns.
    """
    count = 0
    while run_one(conn, worker_name, handlers, tenant_ids):
        count += 1
    return count
