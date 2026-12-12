from datetime import timedelta
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from orderdesk.domain.handoff import Handoff
from orderdesk.domain.reply import ReplyDraft, StoredReply

CLAIM_STALE_AFTER = timedelta(minutes=10)
_REPLY_COLUMNS = """
email_id, kind, language, subject, draft_body, drafted_by, status, final_body, decided_by, created_at, decided_at,
handoff
"""


def create_waiting(
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    draft: ReplyDraft,
    handoff: Handoff | None = None,
) -> None:
    """Idempotent: a retried run finds the row already there."""
    conn.execute(
        """
        INSERT INTO client_replies
            (email_id, tenant_id, kind, language, subject, draft_body, drafted_by, status, handoff)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 'waiting', %s)
        ON CONFLICT (email_id) DO NOTHING
        """,
        (
            email_id,
            tenant_id,
            draft.kind,
            draft.language,
            draft.subject,
            draft.body,
            draft.drafted_by,
            Jsonb(handoff.model_dump(mode="json")) if handoff is not None else None,
        ),
    )


def claim(conn: psycopg.Connection, tenant_id: int, email_id: int, stale_after: timedelta = CLAIM_STALE_AFTER) -> bool:
    row = conn.execute(
        """
        UPDATE client_replies
        SET status = 'deciding', updated_at = now()
        WHERE tenant_id = %s AND email_id = %s
          AND (status = 'waiting' OR (status = 'deciding' AND updated_at < now() - %s))
        RETURNING email_id
        """,
        (tenant_id, email_id, stale_after),
    ).fetchone()
    return row is not None


def release(conn: psycopg.Connection, tenant_id: int, email_id: int) -> None:
    conn.execute(
        """
        UPDATE client_replies
        SET status = 'waiting', updated_at = now()
        WHERE tenant_id = %s AND email_id = %s AND status = 'deciding'
        """,
        (tenant_id, email_id),
    )


def finish(
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    status: Literal["sent", "discarded"],
    reviewer: str,
    final_body: str | None,
) -> None:
    cursor = conn.execute(
        """
        UPDATE client_replies
        SET status = %s, decided_by = %s, final_body = %s, decided_at = now(), updated_at = now()
        WHERE tenant_id = %s AND email_id = %s AND status = 'deciding'
        """,
        (status, reviewer, final_body, tenant_id, email_id),
    )
    if cursor.rowcount != 1:
        raise LookupError(f"reply for email {email_id} not found for tenant {tenant_id}")


def _stored(row: tuple) -> StoredReply:
    fields = [field.strip() for field in _REPLY_COLUMNS.split(",")]
    return StoredReply.model_validate(dict(zip(fields, row, strict=True)))


def get(conn: psycopg.Connection, tenant_id: int, email_id: int) -> StoredReply | None:
    row = conn.execute(
        f"SELECT {_REPLY_COLUMNS} FROM client_replies WHERE tenant_id = %s AND email_id = %s",
        (tenant_id, email_id),
    ).fetchone()
    return None if row is None else _stored(row)


def list_waiting(conn: psycopg.Connection, tenant_id: int) -> list[StoredReply]:
    rows = conn.execute(
        f"""
        SELECT {_REPLY_COLUMNS}
        FROM client_replies
        WHERE tenant_id = %s AND status = 'waiting'
        ORDER BY created_at, email_id
        """,
        (tenant_id,),
    ).fetchall()
    return [_stored(row) for row in rows]
