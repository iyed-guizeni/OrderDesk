"""Structured logs (observability/logs.py) and the API's request line (RequestIds in api/app.py)."""

import json
import logging
import sys

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from orderdesk.api.app import RequestIds
from orderdesk.observability.ids import add_ids, bind_ids
from orderdesk.observability.logs import JsonFormatter, TextWithIds, setup_logging


def _record(message: str, *args, exc_info=None, fields: dict | None = None) -> logging.LogRecord:
    record = logging.LogRecord("orderdesk.jobs.worker", logging.INFO, __file__, 1, message, args, exc_info)
    if fields is not None:
        record.fields = fields
    return record


def test_a_json_line_has_the_time_level_service_message_and_the_ids() -> None:
    with bind_ids(tenant_id=12, email_id=340, job_id=9):
        line = json.loads(JsonFormatter("worker").format(_record("tenant %s email %s status done", 12, 340)))

    assert line["level"] == "INFO" and line["service"] == "worker" and line["logger"] == "orderdesk.jobs.worker"
    assert line["message"] == "tenant 12 email 340 status done"
    assert (line["tenant_id"], line["email_id"], line["job_id"]) == (12, 340, 9)
    assert line["ts"].endswith("+00:00")  # UTC, like the database


def test_extra_fields_are_added_but_never_hide_the_message_or_an_id() -> None:
    with bind_ids(email_id=340):
        record = _record("GET /api/emails 200", fields={"status": 200, "email_id": 1, "message": "other"})
        line = json.loads(JsonFormatter("api").format(record))

    assert line["status"] == 200
    assert line["email_id"] == 340 and line["message"] == "GET /api/emails 200"


def test_an_error_gives_its_type_and_traceback_in_the_same_line() -> None:
    try:
        raise TimeoutError("provider slow")
    except TimeoutError:
        text = JsonFormatter("worker").format(_record("job failed", exc_info=sys.exc_info()))

    assert "\n" not in text  # one line per record: a traceback does not split it
    line = json.loads(text)
    assert line["error_type"] == "TimeoutError" and "Traceback" in line["traceback"]


def test_the_text_line_puts_the_ids_before_the_traceback() -> None:
    try:
        raise ValueError("x")
    except ValueError:
        with bind_ids(email_id=340):
            text = TextWithIds("%(levelname)s %(message)s").format(_record("job failed", exc_info=sys.exc_info()))

    first_line = text.splitlines()[0]
    assert first_line == "INFO job failed [email_id=340]"


def test_the_text_line_is_unchanged_without_ids() -> None:
    assert TextWithIds("%(levelname)s %(message)s").format(_record("started")) == "INFO started"


@pytest.fixture
def restore_root_logger():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield root
    root.handlers[:] = handlers
    root.setLevel(level)


def test_setup_logging_picks_the_format_and_refuses_an_unknown_one(restore_root_logger) -> None:
    setup_logging("api", fmt="json")
    assert isinstance(restore_root_logger.handlers[0].formatter, JsonFormatter)
    setup_logging("api", fmt="text")
    assert isinstance(restore_root_logger.handlers[0].formatter, TextWithIds)
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        setup_logging("api", fmt="xml")


def _app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIds)

    def tenant() -> int:
        add_ids(tenant_id=5)
        return 5

    @app.get("/api/emails")
    def emails(_tenant: int = Depends(tenant)) -> list:
        return []

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/boom")
    def boom() -> None:
        raise RuntimeError("bug")

    @app.get("/index.html")
    def page() -> str:
        return "page"

    return app


def _request_lines(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "orderdesk.api.app"]


def test_each_api_request_logs_one_line_with_its_ids_and_no_query_string(caplog) -> None:
    caplog.set_level(logging.INFO, logger="orderdesk.api.app")
    TestClient(_app()).get("/api/emails?after=12")

    (record,) = _request_lines(caplog)
    assert record.getMessage() == "GET /api/emails 200"
    assert record.fields["path"] == "/api/emails" and record.fields["status"] == 200
    assert isinstance(record.fields["ms"], int)


def test_the_request_line_gets_the_request_id_and_the_tenant(caplog, restore_root_logger) -> None:
    """A handler formats the line during the log call, inside the request: its IDs are still there."""
    lines: list[dict] = []

    class Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.name == "orderdesk.api.app":
                lines.append(json.loads(JsonFormatter("api").format(record)))

    restore_root_logger.addHandler(Keep())
    caplog.set_level(logging.INFO, logger="orderdesk.api.app")
    response = TestClient(_app()).get("/api/emails")

    assert lines[0]["tenant_id"] == 5
    assert lines[0]["request_id"] == response.headers["x-request-id"]


def test_health_checks_and_page_files_are_not_logged(caplog) -> None:
    caplog.set_level(logging.INFO, logger="orderdesk.api.app")
    client = TestClient(_app())
    client.get("/api/health")
    client.get("/index.html")

    assert _request_lines(caplog) == []


def test_a_crash_is_logged_as_a_500(caplog) -> None:
    caplog.set_level(logging.INFO, logger="orderdesk.api.app")
    response = TestClient(_app(), raise_server_exceptions=False).get("/api/boom")

    assert response.status_code == 500
    assert [record.getMessage() for record in _request_lines(caplog)] == ["GET /api/boom 500"]
