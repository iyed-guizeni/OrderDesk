"""Start the visitor API (run the worker next to it: python scripts/run_workers.py).

python scripts/run_api.py                  # http://127.0.0.1:8000, docs at /docs
python scripts/run_api.py --pack ondyna    # sandboxes from another business pack (private demo)

In the container (Render, or `docker run` on a PC), env vars change these things, with no code change:
  API_HOST=0.0.0.0     listen for visitors from outside the container (127.0.0.1 = only this machine)
  PORT                 the port to listen on: Render sets it; the image's default is 7860.
                       API_PORT, if set, wins (handy to run a second API next to another one).
  FRONTEND_DIR=...     also hand out the built page (frontend/dist), since there is no Vite online
  RENDER_GIT_COMMIT    set by Render: the commit running, shown by /api/health (the deploy workflow waits for it)
  FORWARDED_ALLOW_IPS  read by uvicorn itself: which proxy may tell us the visitor's IP (X-Forwarded-For).
                       Default 127.0.0.1 = trust nobody else, so a visitor cannot fake their IP.
  SENTRY_DSN           error tracking (Sentry) on; unset = off, nothing is sent (local dev, tests)
  SENTRY_ENVIRONMENT   the environment name in Sentry (default "production")
  LOG_FORMAT=json      one JSON object per log line, with the IDs (set in the Dockerfile); default: text
"""

import argparse
import logging
import os
from pathlib import Path

import uvicorn
from langchain_core.tracers.langchain import wait_for_all_tracers

from orderdesk.api.app import ApiContext, create_app
from orderdesk.api.captcha import make_captcha_check
from orderdesk.config import load_settings
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.observability.errors import init_error_tracking
from orderdesk.observability.logs import setup_logging
from orderdesk.profiles.packs import DEFAULT_PACK, PACKS, get_pack
from orderdesk.services.quotas import IpHasher
from orderdesk.storage import LocalStorage
from orderdesk.tracing import make_tracing_client, workflow_tracing_enabled
from orderdesk.workflow.tenant_graph import make_graph_opener


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default=os.environ.get("API_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("API_PORT") or os.environ.get("PORT") or "8000"))
    parser.add_argument("--frontend-dir", type=Path, default=os.environ.get("FRONTEND_DIR") or None)
    parser.add_argument("--pack", choices=sorted(PACKS), default=DEFAULT_PACK, help="pack for new sandboxes")
    args = parser.parse_args()
    if args.frontend_dir is not None and not (args.frontend_dir / "index.html").is_file():
        parser.error(f"no index.html in {args.frontend_dir}: run `npm run build` in frontend/ first")

    setup_logging("api")  # JSON lines with the IDs when LOG_FORMAT=json (the container)
    settings = load_settings()
    if init_error_tracking("api"):  # only when SENTRY_DSN is set
        logging.info("error tracking on")  # once, at start-up (ADR 28)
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
            frontend_dir=args.frontend_dir,
            version=os.environ.get("RENDER_GIT_COMMIT") or None,
        )
        # log_config=None: uvicorn's lines go through our format; access_log=False: its access line holds the
        # visitor's IP. RequestIds logs each API request instead, without it.
        uvicorn.run(create_app(context), host=args.host, port=args.port, log_config=None, access_log=False)
    finally:
        checkpointer.conn.close()
        if tracing_client is not None:
            wait_for_all_tracers()


if __name__ == "__main__":
    main()
