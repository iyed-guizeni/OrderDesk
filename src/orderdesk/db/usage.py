"""Daily usage counters for the demo's quotas. All SQL for usage_counters lives here.

take() is one atomic statement: it adds 1 only while the count is under the limit, so two requests at the same
moment can never both get the last unit.
"""

from datetime import date, datetime, timedelta
from typing import Literal

import psycopg

Scope = Literal["sandboxes_per_ip", "emails_per_sandbox", "llm_calls"]
KEEP_DAYS = 2  # counters (and the hashed IPs in them) are deleted after this


def take(conn: psycopg.Connection, scope: Scope, key: str, limit: int, day: date) -> bool:
    """Count one more use today. False (and nothing counted) when the limit is already reached."""
    if limit <= 0:
        return False
    row = conn.execute(
        """
        INSERT INTO usage_counters (day, scope, key, count) VALUES (%(day)s, %(scope)s, %(key)s, 1)
        ON CONFLICT (day, scope, key) DO UPDATE SET count = usage_counters.count + 1
            WHERE usage_counters.count < %(limit)s
        RETURNING count
        """,
        {"day": day, "scope": scope, "key": key, "limit": limit},
    ).fetchone()
    return row is not None


def used(conn: psycopg.Connection, scope: Scope, key: str, day: date) -> int:
    row = conn.execute(
        "SELECT count FROM usage_counters WHERE day = %s AND scope = %s AND key = %s", (day, scope, key)
    ).fetchone()
    return row[0] if row else 0


def delete_old(conn: psycopg.Connection, now: datetime) -> int:
    cursor = conn.execute("DELETE FROM usage_counters WHERE day < %s", (now.date() - timedelta(days=KEEP_DAYS),))
    return cursor.rowcount
