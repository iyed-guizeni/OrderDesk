from datetime import datetime

import psycopg
from pydantic import BaseModel, ConfigDict


class Tenant(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    pack: str
    created_at: datetime
    expires_at: datetime | None


_COLUMNS = "id, name, pack, created_at, expires_at"


def create(
    conn: psycopg.Connection,
    name: str,
    pack: str,
    expires_at: datetime | None,
    tenant_id: int | None = None,
    token_hash: str | None = None,
) -> Tenant:
    if tenant_id is None:
        row = conn.execute(
            f"""
            INSERT INTO tenants (name, pack, expires_at, token_hash)
            VALUES (%s, %s, %s, %s)
            RETURNING {_COLUMNS}
            """,
            (name, pack, expires_at, token_hash),
        ).fetchone()
    else:
        row = conn.execute(
            f"""
            INSERT INTO tenants (id, name, pack, expires_at, token_hash)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING {_COLUMNS}
            """,
            (tenant_id, name, pack, expires_at, token_hash),
        ).fetchone()
    return Tenant.model_validate(dict(zip(Tenant.model_fields, row, strict=True)))


def get(conn: psycopg.Connection, tenant_id: int) -> Tenant | None:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM tenants WHERE id = %s",
        (tenant_id,),
    ).fetchone()
    if row is None:
        return None
    return Tenant.model_validate(dict(zip(Tenant.model_fields, row, strict=True)))


def find_by_token_hash(conn: psycopg.Connection, token_hash: str) -> Tenant | None:
    """The sandbox a browser's session token belongs to (expired ones included: the caller checks)."""
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM tenants WHERE token_hash = %s",
        (token_hash,),
    ).fetchone()
    if row is None:
        return None
    return Tenant.model_validate(dict(zip(Tenant.model_fields, row, strict=True)))


def list_expired(conn: psycopg.Connection, now: datetime) -> list[int]:
    rows = conn.execute(
        """
        SELECT id FROM tenants
        WHERE expires_at IS NOT NULL AND expires_at <= %s
        ORDER BY id
        """,
        (now,),
    ).fetchall()
    return [row[0] for row in rows]


def thread_ids(conn: psycopg.Connection, tenant_id: int) -> list[str]:
    rows = conn.execute(
        """
        SELECT thread_id FROM email_workflows
        WHERE tenant_id = %s
        ORDER BY email_id
        """,
        (tenant_id,),
    ).fetchall()
    return [row[0] for row in rows]


def delete_rows(conn: psycopg.Connection, tenant_id: int) -> None:
    conn.execute("DELETE FROM emails WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM demo_quotations WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM product_synonyms WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM demo_customers WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM demo_products WHERE tenant_id = %s", (tenant_id,))
    conn.execute("DELETE FROM tenants WHERE id = %s", (tenant_id,))
