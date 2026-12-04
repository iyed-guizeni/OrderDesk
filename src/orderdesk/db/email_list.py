"""The sandbox mailbox view: each received email with where its processing stands."""

from datetime import datetime

import psycopg
from pydantic import BaseModel, ConfigDict

from orderdesk.jobs.queue import PROCESS_EMAIL

EMAIL_LIST_LIMIT = 50


class EmailSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    email_id: int
    from_name: str | None
    from_address: str
    subject: str | None
    received_at: datetime
    job_status: str | None  # pending / running / done / failed (the workflow job)
    workflow_status: str | None  # running / waiting_review / reviewing / approved / rejected / finished
    erp_quotation_id: str | None
    reply_status: str | None  # waiting / deciding / sent / discarded


def list_emails(conn: psycopg.Connection, tenant_id: int, limit: int = EMAIL_LIST_LIMIT) -> list[EmailSummary]:
    rows = conn.execute(
        """
        SELECT e.id, e.from_name, e.from_address, e.subject, e.received_at,
               j.status, w.status, w.erp_quotation_id, r.status
        FROM emails e
        LEFT JOIN jobs j ON j.email_id = e.id AND j.kind = %s
        LEFT JOIN email_workflows w ON w.email_id = e.id AND w.tenant_id = e.tenant_id
        LEFT JOIN client_replies r ON r.email_id = e.id AND r.tenant_id = e.tenant_id
        WHERE e.tenant_id = %s
        ORDER BY e.received_at DESC, e.id DESC
        LIMIT %s
        """,
        (PROCESS_EMAIL, tenant_id, limit),
    ).fetchall()
    return [EmailSummary.model_validate(dict(zip(EmailSummary.model_fields, row, strict=True))) for row in rows]
