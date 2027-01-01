"""Error tracking (observability step A2): crashes of the API and the worker go to Sentry, grouped, with the IDs.

Off unless SENTRY_DSN is set: local development and tests send nothing.

An error report leaves our servers, so it carries the minimum. Turned off below: the visitor's IP, cookies, headers,
request bodies, query strings, local variables, SQL values and AI prompts or answers. Removed before sending: every
exception message (it can quote an email or a model answer). What stays is enough to fix a bug: the exception type,
the stack trace (our code, public anyway), the log message we wrote, our log lines before it, and the shared IDs
(tenant, email, job, trace, request) as tags, to find the same email in the logs, the database and LangSmith.
"""

import logging
import os
from typing import Any, Literal

import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from orderdesk.observability.ids import current_ids
from orderdesk.tracing import EMAIL_ADDRESS

Service = Literal["api", "worker"]
REMOVED = "[removed: may quote client text]"

# sentry-sdk 3 collects much of this by default: switch every kind of request and user data off, explicitly.
DATA_COLLECTION: dict[str, Any] = {
    "user_info": False,  # no IP address, no user
    "cookies": {"mode": "off"},  # the sandbox cookie is a secret
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],  # no request bodies: a free-text email is one
    "url_query_params": {"mode": "off"},
    "gen_ai": {"inputs": False, "outputs": False},  # no prompts, no model answers
    "mcp": {"inputs": False, "outputs": False},
    "graphql": {"document": False, "variables": False},
    "database_query_data": False,  # no SQL parameter values
    "queues": False,
    "stack_frame_variables": False,  # local variables can hold an email body
}


def init_error_tracking(service: Service, *, dsn: str | None = None, transport: Transport | None = None) -> bool:
    """Start error tracking for this process if SENTRY_DSN is set. Returns whether it is on.

    Reported: unhandled API errors (5xx), and every log record at ERROR or above (with its traceback when logged
    with exc_info): the worker logs a job that has used all its attempts that way. `transport` is for tests.
    """
    dsn = dsn or os.environ.get("SENTRY_DSN") or None
    if dsn is None:
        return False
    integrations: list[Any] = [
        # Our log lines become breadcrumbs (the story before the error); ERROR records become events.
        # level=None: log records are not shipped to Sentry's separate log storage (the free quota is for errors).
        LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=logging.INFO)
    ]
    if service == "api":
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration

        integrations += [StarletteIntegration(), FastApiIntegration()]
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("SENTRY_ENVIRONMENT") or "production",
        release=os.environ.get("RENDER_GIT_COMMIT") or None,  # which deploy broke it
        integrations=integrations,
        auto_enabling_integrations=False,  # no automatic LangChain, OpenAI or httpx hooks: they would see prompts
        data_collection=DATA_COLLECTION,
        max_request_body_size="never",
        traces_sample_rate=None,  # errors only: no performance tracing
        before_send=make_before_send(service),
        before_breadcrumb=keep_log_breadcrumb,
        transport=transport,
    )
    return True


def make_before_send(service: Service):
    """The last check on every error report before it leaves: remove what may quote a client, add the IDs."""

    def before_send(event: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any]:
        tags = event.setdefault("tags", {})
        tags["service"] = service
        tags.update({key: str(value) for key, value in current_ids().items()})
        for exception in (event.get("exception") or {}).get("values") or []:
            if exception.get("value"):
                exception["value"] = REMOVED
            for frame in (exception.get("stacktrace") or {}).get("frames") or []:
                frame.pop("vars", None)
        if "logentry" in event:
            event["logentry"] = _scrub(event["logentry"])
        if "message" in event:
            event["message"] = _scrub(event["message"])
        request = event.get("request")
        if isinstance(request, dict):
            url = str(request.get("url", "")).split("?", 1)[0]
            event["request"] = {"method": request.get("method"), "url": url}
        event.pop("user", None)
        return event

    return before_send


def keep_log_breadcrumb(crumb: dict[str, Any], _hint: dict[str, Any]) -> dict[str, Any] | None:
    """Keep only our log lines as breadcrumbs (no outgoing-HTTP crumbs: URLs with parameters), without addresses."""
    if crumb.get("type") != "log":
        return None
    if "message" in crumb:
        crumb["message"] = _scrub(crumb["message"])
    return crumb


def _scrub(value: Any) -> Any:
    """Remove email addresses from log text (our messages should hold none; a third-party one might)."""
    if isinstance(value, str):
        return EMAIL_ADDRESS.sub("[redacted]", value)
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(item) for item in value]
    return value
