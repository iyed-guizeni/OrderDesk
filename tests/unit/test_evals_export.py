import json
from datetime import UTC, datetime
from uuid import UUID

from orderdesk.db.review_outcomes import StoredOutcome
from orderdesk.domain.email import EmailContext
from orderdesk.domain.review_outcome import LineOutcome
from orderdesk.evals_export import eval_case


def test_eval_case_excludes_removed_and_client_wording() -> None:
    stored = StoredOutcome(
        email_id=42,
        trace_id=UUID("12345678-1234-5678-1234-567812345678"),
        reviewer="reviewer",
        created_at=datetime.now(UTC),
        outcome="corrected",
        po_number="PO-1",
        lines=[
            LineOutcome(
                line_index=0,
                kind="code_changed",
                proposed_code="PF60375",
                final_code="PF60376",
                proposed_quantity=1,
                final_quantity=1,
                proposed_by="search",
            ),
            LineOutcome(
                line_index=1,
                kind="removed",
                proposed_code="PH60251",
                final_code=None,
                proposed_quantity=2,
                final_quantity=None,
                proposed_by="agent",
            ),
        ],
    )
    email = EmailContext(
        tenant_id=999,
        email_id=42,
        sender="synthetic@example.com",
        sent_at=datetime(2026, 11, 29, 12, 0, tzinfo=UTC),
        subject="Commande",
        body="Client wording stays only in the email field",
        is_reply=False,
    )
    case = eval_case(stored, email)
    assert set(case) == {"id", "difficulty", "note", "email", "expected"}
    assert case["expected"]["lines"] == [{"code": "PF60376"}]
    assert "raw_text" not in case["note"]
    assert "Client wording stays only" not in case["note"]
    json.dumps(case)
