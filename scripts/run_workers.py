"""Start the production worker.

python scripts/run_workers.py          # runs until Ctrl+C
python scripts/run_workers.py --once   # processes waiting jobs, then exits
"""

import argparse
import logging

from langchain_core.tracers.langchain import wait_for_all_tracers

from orderdesk.catalogue.backends import open_erp_backend
from orderdesk.config import load_settings
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.feedback import LangSmithFeedback, make_send_feedback
from orderdesk.jobs.queue import PROCESS_EMAIL, SEND_FEEDBACK
from orderdesk.jobs.worker import HANDLERS, default_worker_name, make_process_email, run_forever, run_until_empty
from orderdesk.profiles.packs import get_pack
from orderdesk.storage import LocalStorage
from orderdesk.tracing import make_tracing_client, workflow_tracing_enabled
from orderdesk.workflow.app import build_app_graph


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="process waiting jobs, then exit")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()
    worker_name = default_worker_name()
    storage = LocalStorage(settings.storage_dir)
    checkpointer = open_checkpointer(settings.database_url)
    adapter_conn = connect(settings.database_url)
    tracing_client = make_tracing_client() if workflow_tracing_enabled() else None
    backend = None
    try:
        backend = open_erp_backend(settings, adapter_conn)
        pack = get_pack(settings.business_pack)
        logging.info("ERP backend: %s", backend.name)
        logging.info("business pack: %s", pack.name)
        synonyms = PostgresSynonyms(adapter_conn, settings.tenant_id)
        graph = build_app_graph(
            storage,
            backend.catalogue,
            checkpointer,
            backend.writer,
            synonyms,
            profile=pack.profile,
        )
        feedback_sender = LangSmithFeedback(tracing_client) if tracing_client is not None else None
        handlers = {
            **HANDLERS,
            PROCESS_EMAIL: make_process_email(graph, tracing_client),
            SEND_FEEDBACK: make_send_feedback(feedback_sender),
        }
        with connect(settings.database_url) as conn:
            if args.once:
                count = run_until_empty(conn, worker_name, handlers, [settings.tenant_id])
                print(f"processed {count} job(s)")
            else:
                run_forever(conn, worker_name, handlers=handlers, tenant_ids=[settings.tenant_id])
    finally:
        if backend is not None:
            backend.close()
        adapter_conn.close()
        checkpointer.conn.close()
        if tracing_client is not None:
            wait_for_all_tracers()


if __name__ == "__main__":
    main()
