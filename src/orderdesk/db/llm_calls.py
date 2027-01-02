"""The llm_calls table (observability B2)."""

from datetime import datetime, timedelta

import psycopg

from orderdesk.llm.client import LlmCall

KEEP_DAYS = 90


def insert(conn: psycopg.Connection, call: LlmCall, tenant_id: int | None, email_id: int | None) -> None:
    conn.execute(
        """
        INSERT INTO llm_calls (tenant_id, email_id, task, provider, model, ok, attempts, fallback, ms,
                               tokens_in, tokens_out, prompt_sha)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            tenant_id,
            email_id,
            call.task,
            call.provider,
            call.model,
            call.ok,
            call.attempts,
            call.fallback,
            call.ms,
            call.tokens_in,
            call.tokens_out,
            call.prompt_sha,
        ),
    )


def delete_old(conn: psycopg.Connection, now: datetime) -> int:
    cursor = conn.execute("DELETE FROM llm_calls WHERE created_at < %s", (now - timedelta(days=KEEP_DAYS),))
    return cursor.rowcount
