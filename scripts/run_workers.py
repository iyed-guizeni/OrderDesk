"""Start the production worker.

python scripts/run_workers.py          # runs until Ctrl+C
python scripts/run_workers.py --once   # processes waiting jobs, then exits
python scripts/run_workers.py --tenant 1003 --tenant 1004   # only these tenants

While it runs, it also deletes expired sandboxes and old usage counters once an hour (demo ERP only), the same
cleanup as `scripts/sandbox.py delete-expired`: a hosted container has no cron to run that command.

SENTRY_DSN set: an email that has used all its attempts is reported to Sentry (see orderdesk/observability/errors.py).
"""

import argparse
import logging
from datetime import UTC, datetime

from langchain_core.tracers.langchain import wait_for_all_tracers

from orderdesk.config import load_settings
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.feedback import LangSmithFeedback, make_send_feedback
from orderdesk.jobs.queue import PROCESS_EMAIL, SEND_FEEDBACK
from orderdesk.jobs.worker import (
    HANDLERS,
    Every,
    default_worker_name,
    make_tenant_process_email,
    run_forever,
    run_until_empty,
)
from orderdesk.observability.errors import init_error_tracking
from orderdesk.observability.logs import setup_logging
from orderdesk.observability.memory import MemoryWatch
from orderdesk.profiles.packs import get_pack
from orderdesk.services.sandbox import clean_up
from orderdesk.storage import LocalStorage
from orderdesk.tracing import make_tracing_client, workflow_tracing_enabled
from orderdesk.workflow.tenant_graph import GraphCache, make_graph_opener

CLEANUP_EVERY_SECONDS = 60 * 60
MEMORY_CHECK_EVERY_SECONDS = 5 * 60


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="process waiting jobs, then exit")
    parser.add_argument("--tenant", type=int, action="append", help="only these tenants (repeatable)")
    args = parser.parse_args()

    setup_logging("worker")  # JSON lines with the IDs when LOG_FORMAT=json (the container)
    settings = load_settings()
    if init_error_tracking("worker"):  # only when SENTRY_DSN is set
        logging.info("error tracking on")
    worker_name = default_worker_name()
    storage = LocalStorage(settings.storage_dir)
    checkpointer = open_checkpointer(settings.database_url)
    adapter_conn = connect(settings.database_url)
    tracing_client = make_tracing_client() if workflow_tracing_enabled() else None
    graphs = None
    try:
        pack = get_pack(settings.business_pack)
        logging.info("ERP backend: %s", settings.erp_backend)
        logging.info("default business pack (dev tenants): %s", pack.name)
        graphs = GraphCache(make_graph_opener(settings, storage, checkpointer), adapter_conn)
        # Demo ERP: every tenant (dev tenants and sandboxes) has its own data -> serve them all.
        # Odoo: one real company -> only TENANT_ID.
        tenant_ids = None if settings.erp_backend == "demo" else [settings.tenant_id]
        if args.tenant:
            tenant_ids = args.tenant
        logging.info("tenants: %s", "all" if tenant_ids is None else tenant_ids)
        feedback_sender = LangSmithFeedback(tracing_client) if tracing_client is not None else None
        handlers = {
            **HANDLERS,
            PROCESS_EMAIL: make_tenant_process_email(graphs, tracing_client),
            SEND_FEEDBACK: make_send_feedback(feedback_sender),
        }
        with connect(settings.database_url) as conn:
            if args.once:
                count = run_until_empty(conn, worker_name, handlers, tenant_ids)
                print(f"processed {count} job(s)")
            else:
                chores = []
                memory_watch = MemoryWatch()
                if memory_watch.start():
                    chores.append(Every(MEMORY_CHECK_EVERY_SECONDS, memory_watch))
                if settings.erp_backend == "demo":  # sandboxes exist only with the demo ERP

                    def cleanup() -> None:
                        done = clean_up(conn, checkpointer, datetime.now(UTC))
                        logging.info(
                            "cleanup: %d expired sandbox(es), %d old usage counter(s), %d old LLM call(s)",
                            len(done.sandboxes),
                            done.old_counters,
                            done.old_llm_calls,
                        )

                    chores.append(Every(CLEANUP_EVERY_SECONDS, cleanup))
                run_forever(conn, worker_name, handlers=handlers, tenant_ids=tenant_ids, chores=chores)
    finally:
        if graphs is not None:
            graphs.close()
        adapter_conn.close()
        checkpointer.conn.close()
        if tracing_client is not None:
            wait_for_all_tracers()


if __name__ == "__main__":
    main()
