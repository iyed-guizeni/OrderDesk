import logging

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from orderdesk.observability.errors import REMOVED, init_error_tracking, keep_log_breadcrumb, make_before_send
from orderdesk.observability.ids import bind_ids

FAKE_DSN = "https://public@sentry.invalid/1"  # never contacted: the test transport keeps the reports
# A model answer quoting the client, as it reaches an exception message at run time (not written in the code).
MODEL_ANSWER = "Merci de nous livrer 3 mitigeurs"


class KeepReports(Transport):
    def __init__(self) -> None:
        super().__init__()
        self.events: list[dict] = []

    def capture_envelope(self, envelope) -> None:
        event = envelope.get_event()
        if event is not None:
            self.events.append(event)


@pytest.fixture
def reports():
    transport = KeepReports()
    assert init_error_tracking("worker", dsn=FAKE_DSN, transport=transport)
    yield transport
    sentry_sdk.get_client().close()
    # Back to a client that sends nothing. dsn="" on purpose: with no dsn, the SDK reads SENTRY_DSN from the env.
    sentry_sdk.init(dsn="")


def test_off_without_a_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert init_error_tracking("api") is False


def test_an_error_log_becomes_a_report_with_the_ids_and_without_the_message(
    reports: KeepReports, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="orderdesk.test")  # the level the scripts set (basicConfig INFO)
    log = logging.getLogger("orderdesk.test")
    with bind_ids(tenant_id=3, email_id=41, job_id=7):
        log.info("node finished")  # a breadcrumb: the story before the error
        try:
            raise ValueError(f"the LLM gave no valid answer (got {MODEL_ANSWER!r})")
        except ValueError:
            log.error("tenant %s email %s failed", 3, 41, exc_info=True)
    sentry_sdk.flush()

    [event] = reports.events
    expected = {"service": "worker", "tenant_id": "3", "email_id": "41", "job_id": "7"}
    assert expected.items() <= event["tags"].items()
    [exception] = event["exception"]["values"]
    assert exception["type"] == "ValueError"
    assert exception["value"] == REMOVED  # the client's wording never leaves
    assert MODEL_ANSWER not in str(event)
    assert all("vars" not in frame for frame in exception["stacktrace"]["frames"])
    assert [crumb["message"] for crumb in event["breadcrumbs"]["values"]] == ["node finished"]


def test_a_warning_is_not_reported(reports: KeepReports) -> None:
    logging.getLogger("orderdesk.test").warning("a provider timed out, retrying")
    sentry_sdk.flush()
    assert reports.events == []


def test_request_data_is_cut_down_to_method_and_path() -> None:
    event = {
        "request": {
            "method": "POST",
            "url": "https://demo.example/api/mailbox/send?after=3",
            "headers": {"cookie": "orderdesk_sandbox=secret"},
            "data": {"body": "Bonjour"},
            "env": {"REMOTE_ADDR": "203.0.113.9"},
        },
        "user": {"ip_address": "203.0.113.9"},
        "logentry": {"message": "mail from %s", "params": ["achats@plomberie-durand.example"]},
    }
    sent = make_before_send("api")(event, {})
    assert sent["request"] == {"method": "POST", "url": "https://demo.example/api/mailbox/send"}
    assert "user" not in sent
    assert sent["logentry"]["params"] == ["[redacted]"]


def test_only_log_breadcrumbs_are_kept() -> None:
    assert keep_log_breadcrumb({"type": "http", "data": {"url": "https://api.example/?key=x"}}, {}) is None
    crumb = keep_log_breadcrumb({"type": "log", "message": "from achats@plomberie-durand.example"}, {})
    assert crumb == {"type": "log", "message": "from [redacted]"}
