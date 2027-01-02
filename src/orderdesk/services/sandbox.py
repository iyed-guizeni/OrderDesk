from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from typing import Protocol
from uuid import uuid4

import psycopg

from orderdesk.db import llm_calls, tenants, usage
from orderdesk.db.demo_erp import seed_catalogue
from orderdesk.db.tenants import Tenant
from orderdesk.domain.pack import BusinessPack, SampleEmail

SANDBOX_HOURS = 24


class ThreadDeleter(Protocol):
    def delete_thread(self, thread_id: str) -> None: ...


def create_sandbox(
    conn: psycopg.Connection,
    pack: BusinessPack,
    name: str,
    now: datetime,
    hours: int = SANDBOX_HOURS,
    tenant_id: int | None = None,
    token_hash: str | None = None,
) -> Tenant:
    """Create the sandbox tenant row and seed its catalogue in one transaction.
    token_hash: sha256 of the browser's session token (API sandboxes); None for CLI sandboxes."""
    expires_at = now + timedelta(hours=hours)
    with conn.transaction():
        tenant = tenants.create(conn, name, pack.name, expires_at, tenant_id, token_hash)
        seed_catalogue(conn, tenant.id, pack.products, pack.customers, pack.past_orders)
    return tenant


def delete_sandbox(conn: psycopg.Connection, checkpointer: ThreadDeleter, tenant_id: int) -> None:
    """Delete a sandbox and all its checkpoint threads, refusing non-sandbox tenants."""
    tenant = tenants.get(conn, tenant_id)
    if tenant is None or tenant.expires_at is None:
        raise ValueError(f"tenant {tenant_id} is not a sandbox")

    thread_ids = tenants.thread_ids(conn, tenant_id)
    for thread_id in thread_ids:
        checkpointer.delete_thread(thread_id)

    with conn.transaction():
        tenants.delete_rows(conn, tenant_id)


def delete_expired_sandboxes(
    conn: psycopg.Connection,
    checkpointer: ThreadDeleter,
    now: datetime,
) -> list[int]:
    """Delete every expired sandbox and return tenant ids in order."""
    deleted: list[int] = []
    for tenant_id in tenants.list_expired(conn, now):
        delete_sandbox(conn, checkpointer, tenant_id)
        deleted.append(tenant_id)
    return deleted


@dataclass(frozen=True)
class Cleanup:
    sandboxes: list[int]  # ids of the expired sandboxes deleted
    old_counters: int  # usage counters past their retention (the hashed IPs go with them)
    old_llm_calls: int = 0


def clean_up(conn: psycopg.Connection, checkpointer: ThreadDeleter, now: datetime) -> Cleanup:
    """The housekeeping run by `scripts/sandbox.py delete-expired` and, every hour, by the worker."""
    sandboxes = delete_expired_sandboxes(conn, checkpointer, now)
    return Cleanup(
        sandboxes=sandboxes,
        old_counters=usage.delete_old(conn, now),
        old_llm_calls=llm_calls.delete_old(conn, now),
    )


def build_sample_eml(pack: BusinessPack, sample: SampleEmail, now: datetime) -> bytes:
    """Build a fresh synthetic sample email with a new Message-ID."""
    return build_eml(pack, sample.sender_name, sample.sender, sample.subject, sample.body, now)


def build_eml(pack: BusinessPack, sender_name: str, sender: str, subject: str, body: str, now: datetime) -> bytes:
    """Build a synthetic email from a client to the pack's mailbox, with a new Message-ID."""
    message = EmailMessage()
    message["Message-ID"] = f"<sample-{uuid4().hex}@orderdesk.synthetic>"
    message["From"] = formataddr((sender_name, sender))
    message["To"] = pack.mailbox
    message["Subject"] = subject
    message["Date"] = format_datetime(now)
    message.set_content(body)
    return message.as_bytes()
