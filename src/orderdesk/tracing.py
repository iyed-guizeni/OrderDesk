import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langsmith import Client, tracing_context

REDACTED = "[redacted]"
SENSITIVE_KEYS = {
    "sender",
    "from_address",
    "reply_to",
    "to",
    "cc",
    "message_id",
    "in_reply_to",
    "references",
    "storage_key",
    "sha256",
    "customer_name_as_written",
    "contact_name",  # Extract's copies of the signature (the body itself stays)
}
EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def workflow_tracing_enabled() -> bool:
    return os.environ.get("WORKFLOW_TRACING", "").lower() == "true"


def redact(data: Any) -> Any:
    if hasattr(data, "model_dump"):
        data = data.model_dump(mode="json")
    if isinstance(data, dict):
        result = {}
        for key, value in data.items():
            if key in SENSITIVE_KEYS:
                result[key] = REDACTED
            elif key == "customer" and isinstance(value, dict):
                result[key] = {"id": value.get("id")}
            else:
                result[key] = redact(value)
        return result
    if isinstance(data, list):
        return [redact(value) for value in data]
    if isinstance(data, tuple):
        return tuple(redact(value) for value in data)
    if isinstance(data, str):
        return EMAIL_ADDRESS.sub(REDACTED, data)
    return data


def make_tracing_client() -> Client:
    return Client(hide_inputs=redact, hide_outputs=redact)


@contextmanager
def workflow_trace(client: Client | None) -> Iterator[None]:
    if client is None:
        yield
        return
    with tracing_context(enabled=True, client=client):
        yield
