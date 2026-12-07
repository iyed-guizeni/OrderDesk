"""Start the visitor API (run the worker next to it: python scripts/run_workers.py).

python scripts/run_api.py                  # http://127.0.0.1:8000, docs at /docs
python scripts/run_api.py --pack ondyna    # sandboxes from another business pack (private demo)
"""

import argparse
import logging

import uvicorn
from langchain_core.tracers.langchain import wait_for_all_tracers

from orderdesk.api.app import ApiContext, create_app
from orderdesk.api.captcha import make_captcha_check
from orderdesk.config import load_settings
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.profiles.packs import DEFAULT_PACK, PACKS, get_pack
from orderdesk.services.quotas import IpHasher
from orderdesk.storage import LocalStorage
from orderdesk.tracing import make_tracing_client, workflow_tracing_enabled
from orderdesk.workflow.tenant_graph import make_graph_opener


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--pack", choices=sorted(PACKS), default=DEFAULT_PACK, help="pack for new sandboxes")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = load_settings()  # once, at start-up (ADR 28)
    storage = LocalStorage(settings.storage_dir)
    checkpointer = open_checkpointer(settings.database_url)
    tracing_client = make_tracing_client() if workflow_tracing_enabled() else None
    try:
        context = ApiContext(
            settings=settings,
            pack=get_pack(args.pack),
            storage=storage,
            checkpointer=checkpointer,
            open_graph=make_graph_opener(settings, storage, checkpointer),
            tracing_client=tracing_client,
            captcha=make_captcha_check(settings.turnstile_secret),
            hash_ip=IpHasher(settings.ip_hash_secret),
        )
        uvicorn.run(create_app(context), host=args.host, port=args.port)
    finally:
        checkpointer.conn.close()
        if tracing_client is not None:
            wait_for_all_tracers()


if __name__ == "__main__":
    main()
