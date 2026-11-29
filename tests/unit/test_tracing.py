import json

import pytest
from langsmith import utils

from orderdesk.domain.catalogue import Customer, Product
from orderdesk.domain.email import AttachmentRef, EmailContext
from orderdesk.domain.resolution import LineResolution, ResolvedOrder
from orderdesk.tracing import make_tracing_client, redact, workflow_trace
from orderdesk.workflow.state import WorkflowState


def test_redact_workflow_state_keeps_safe_fields_and_hides_sensitive() -> None:
    email = EmailContext(
        tenant_id=999,
        email_id=42,
        sender="private@example.com",
        sent_at="2026-11-29T12:00:00+00:00",
        subject="Synthetic",
        body="Please keep this body",
        is_reply=False,
        attachments=[AttachmentRef(filename="po.pdf", content_type="application/pdf", storage_key="private-key")],
    )
    state = WorkflowState(
        email=email,
        resolved_order=ResolvedOrder(
            customer=Customer(id=7, name="Private Customer"),
            lines=[
                LineResolution(
                    line_index=0,
                    status="resolved",
                    product=Product(code="PF60375", name="Tap", family="Tap", list_price=1),
                    method="exact_code",
                    next_step="done",
                )
            ],
        ),
    )
    rendered = json.dumps(redact(state))
    assert "private@example.com" not in rendered
    assert "Private Customer" not in rendered
    assert "private-key" not in rendered
    assert '"email_id": 42' in rendered
    assert "Please keep this body" in rendered
    assert "PF60375" in rendered


def test_redact_replaces_address_in_free_text() -> None:
    assert redact("send a reply to buyer@example.com") == "send a reply to [redacted]"


def test_redact_does_not_mutate_input() -> None:
    value = {"sender": "buyer@example.com", "nested": {"storage_key": "secret"}}
    original = {"sender": "buyer@example.com", "nested": {"storage_key": "secret"}}
    redact(value)
    assert value == original


def test_workflow_trace_none_does_not_enable_tracing() -> None:
    with workflow_trace(None):
        assert not utils.tracing_is_enabled()


def test_make_tracing_client_has_redacting_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGSMITH_API_KEY", "dummy")
    client = make_tracing_client()
    assert client._hide_inputs is redact
    assert client._hide_outputs is redact


def test_redact_hides_the_names_extract_copied_from_the_signature() -> None:
    from orderdesk.tracing import REDACTED, redact

    order = {"customer_name_as_written": "Sanitaire X", "contact_name": "J. Doe", "lines": []}
    out = redact({"extracted_order": order})
    assert out == {"extracted_order": {"customer_name_as_written": REDACTED, "contact_name": REDACTED, "lines": []}}
