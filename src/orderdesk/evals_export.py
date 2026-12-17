"""Turn corrected reviews into candidate end-to-end eval cases (a person curates them into the real set)."""
import os
import json
from pathlib import Path

import psycopg

from orderdesk.db.review_outcomes import StoredOutcome, list_corrected
from orderdesk.domain.email import EmailContext
from orderdesk.intake.repository import load_email_context


def write_candidates(conn: psycopg.Connection, tenant_id: int, target: Path) -> int:
    """Write one case per corrected review of the tenant to `target` (overwritten). Returns how many."""
    rows = [
        eval_case(stored, load_email_context(conn, tenant_id, stored.email_id))
        for stored in list_corrected(conn, tenant_id)
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return len(rows)


def eval_case(stored: StoredOutcome, email: EmailContext) -> dict:
    note_parts = []
    for line in stored.lines:
        if line.kind == "removed":
            note_parts.append(f"line {line.line_index}: removed")
        elif line.kind != "unchanged":
            before = line.proposed_code or "unresolved"
            after = line.final_code or "removed"
            by = f"proposed by {line.proposed_by}" if line.proposed_by is not None else "proposed by none"
            note_parts.append(f"line {line.line_index}: {before} -> {after} ({line.kind}, {by})")

    return {
        "id": f"review-{email.email_id}",
        "difficulty": "from_review",
        "note": "; ".join(note_parts),
        "email": {
            "sender": email.sender,
            "sent_at": email.sent_at.isoformat(),
            "subject": email.subject,
            "body": email.body,
            "is_reply": email.is_reply,
        },
        "expected": {
            "label": "new_order",
            "po_number": stored.po_number,
            "lines": [{"code": line.final_code} for line in stored.lines if line.final_code is not None],
        },
    }
