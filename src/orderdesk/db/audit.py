"""The audit log: who did what at the human gates (review and reply). Written by the services, never by the model."""

from datetime import datetime
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

AuditAction = Literal["submitted", "approved", "rejected", "refused", "reply_sent", "reply_discarded"]


class AuditEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    email_id: int
    actor: str
    role: str | None
    action: AuditAction
    details: dict
    created_at: datetime


def record(
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    actor: str,
    role: str | None,
    action: AuditAction,
    details: dict | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (tenant_id, email_id, actor, role, action, details)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (tenant_id, email_id, actor, role, action, Jsonb(details or {})),
    )


def list_for_email(conn: psycopg.Connection, tenant_id: int, email_id: int) -> list[AuditEvent]:
    rows = conn.execute(
        """
        SELECT email_id, actor, role, action, details, created_at
        FROM audit_events
        WHERE tenant_id = %s AND email_id = %s
        ORDER BY id
        """,
        (tenant_id, email_id),
    ).fetchall()
    return [AuditEvent.model_validate(dict(zip(AuditEvent.model_fields, row, strict=True))) for row in rows]
