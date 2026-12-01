from datetime import datetime
from uuid import UUID

import psycopg

from orderdesk.domain.review_outcome import ReviewOutcome


class StoredOutcome(ReviewOutcome):
    email_id: int
    trace_id: UUID | None
    reviewer: str
    created_at: datetime


def record(
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    trace_id: UUID | None,
    reviewer: str,
    outcome: ReviewOutcome,
) -> None:
    conn.execute(
        """
        INSERT INTO review_outcomes
            (email_id, tenant_id, trace_id, outcome, reviewer, po_number, lines, reject_reason)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (email_id) DO NOTHING
        """,
        (
            email_id,
            tenant_id,
            trace_id,
            outcome.outcome,
            reviewer,
            outcome.po_number,
            psycopg.types.json.Jsonb(outcome.model_dump(mode="json")["lines"]),
            outcome.reject_reason,
        ),
    )


def _stored(row: tuple) -> StoredOutcome:
    email_id, trace_id, reviewer, created_at, po_number, lines, outcome, reject_reason = row
    return StoredOutcome(
        email_id=email_id,
        trace_id=trace_id,
        reviewer=reviewer,
        created_at=created_at,
        outcome=outcome,
        po_number=po_number,
        lines=lines,
        reject_reason=reject_reason,
    )


def get(conn: psycopg.Connection, tenant_id: int, email_id: int) -> StoredOutcome | None:
    row = conn.execute(
        """
        SELECT email_id, trace_id, reviewer, created_at, po_number, lines, outcome, reject_reason
        FROM review_outcomes
        WHERE tenant_id = %s AND email_id = %s
        """,
        (tenant_id, email_id),
    ).fetchone()
    return None if row is None else _stored(row)


def list_corrected(conn: psycopg.Connection, tenant_id: int) -> list[StoredOutcome]:
    rows = conn.execute(
        """
        SELECT email_id, trace_id, reviewer, created_at, po_number, lines, outcome, reject_reason
        FROM review_outcomes
        WHERE tenant_id = %s AND outcome = 'corrected'
        ORDER BY created_at, email_id
        """,
        (tenant_id,),
    ).fetchall()
    return [_stored(row) for row in rows]
