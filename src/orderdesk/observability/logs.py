"""Structured logs (observability step A1): every line carries the shared IDs, as JSON in the container.

LOG_FORMAT=json (set in the Dockerfile): one JSON object per line, so Render's log search finds every line of one
email with `"email_id": 340`. Unset or "text" (a PC): the usual readable line, with the IDs at the end.

The IDs come from the scope in ids.py (the worker opens one per job, the API one per request), so no log call has to
pass them. Extra fields for one line: log.info("...", extra={"fields": {...}}). Our log messages hold IDs, counts and
codes only, never an email body, subject, sender or client wording (data minimisation): the format does not change
that rule, it only makes the lines searchable.
"""

import json
import logging
import os
from datetime import UTC, datetime
from typing import Literal

from orderdesk.observability.ids import current_ids

Service = Literal["api", "worker"]
TEXT_FORMAT = "%(asctime)s %(levelname)s %(message)s"


class JsonFormatter(logging.Formatter):
    """One log record → one JSON line: time, level, service, logger, message, the IDs, extra fields, the error."""

    def __init__(self, service: Service) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
            **current_ids(),
        }
        for key, value in (getattr(record, "fields", None) or {}).items():
            line.setdefault(key, value)  # an extra field never hides the time, level, message or an ID
        if record.exc_info:
            line["error_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            line["traceback"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)


class TextWithIds(logging.Formatter):
    """The readable line for a PC, with the IDs and extra fields at the end: `... [tenant_id=12 email_id=340]`."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        pairs = {**current_ids(), **(getattr(record, "fields", None) or {})}
        if not pairs:
            return text
        suffix = " ".join(f"{key}={value}" for key, value in pairs.items())
        first, newline, rest = text.partition("\n")  # before a traceback, not after it
        return f"{first} [{suffix}]{newline}{rest}"


def setup_logging(service: Service, *, fmt: str | None = None) -> None:
    """Send every log record (ours, uvicorn's, libraries') at INFO and above to stderr, in one format."""
    fmt = (fmt or os.environ.get("LOG_FORMAT") or "text").lower()
    if fmt not in ("json", "text"):
        raise ValueError(f"LOG_FORMAT must be json or text, not {fmt!r}")
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(service) if fmt == "json" else TextWithIds(TEXT_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
