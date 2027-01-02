"""Workflow events, per tenant, for the live demo view.

seq is gap-free and in commit order per tenant: each insert takes a per-tenant advisory lock held until its commit,
so the next insert waits and gets seq + 1. A reader that saw seq N can always ask for seq > N and miss nothing.
(A global BIGSERIAL would not do: two writers can commit ids 11 then 10, and a reader at 11 would skip 10.)
"""

from datetime import datetime
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

EventType = Literal[
    "node_started", "node_finished", "node_failed", "tool_call", "llm_call", "waiting", "finished", "failed"
]
EVENTS_LOCK = 7_310_002  # first key of pg_advisory_xact_lock(key, tenant_id); 7_310_001 is the migrations lock
EVENTS_PAGE = 200


class Event(BaseModel):
    model_config = ConfigDict(frozen=True)

    seq: int
    email_id: int
    type: EventType
    node: str | None
    facts: dict
    ms: int | None
    created_at: datetime


def append(
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    event_type: EventType,
    node: str | None = None,
    facts: dict | None = None,
    ms: int | None = None,
) -> int:
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (EVENTS_LOCK, tenant_id))
        row = conn.execute(
            """
            INSERT INTO events (tenant_id, seq, email_id, type, node, facts, ms)
            SELECT %s, coalesce(max(seq), 0) + 1, %s, %s, %s, %s, %s
            FROM events WHERE tenant_id = %s
            RETURNING seq
            """,
            (tenant_id, email_id, event_type, node, Jsonb(facts or {}), ms, tenant_id),
        ).fetchone()
    return row[0]


def list_after(conn: psycopg.Connection, tenant_id: int, after_seq: int, limit: int = EVENTS_PAGE) -> list[Event]:
    rows = conn.execute(
        """
        SELECT seq, email_id, type, node, facts, ms, created_at
        FROM events
        WHERE tenant_id = %s AND seq > %s
        ORDER BY seq
        LIMIT %s
        """,
        (tenant_id, after_seq, limit),
    ).fetchall()
    return [Event.model_validate(dict(zip(Event.model_fields, row, strict=True))) for row in rows]


def make_sink(conn: psycopg.Connection, tenant_id: int, email_id: int):
    """An EventSink (workflow/events.py) that stores events for one email."""

    def sink(event_type: EventType, node: str | None = None, facts: dict | None = None, ms: int | None = None) -> None:
        append(conn, tenant_id, email_id, event_type, node, facts, ms)

    return sink
