"""Create and manage synthetic sandboxes."""

import argparse
from datetime import UTC, datetime

from orderdesk.config import load_settings
from orderdesk.db import usage
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.db.tenants import get as get_tenant
from orderdesk.intake.service import ingest_email
from orderdesk.profiles.packs import get_pack
from orderdesk.services.sandbox import (
    SANDBOX_HOURS,
    build_sample_eml,
    create_sandbox,
    delete_expired_sandboxes,
    delete_sandbox,
)
from orderdesk.storage import LocalStorage


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create")
    create.add_argument("--name", default="Sandbox")
    create.add_argument("--hours", type=int, default=SANDBOX_HOURS)

    commands.add_parser("samples")

    send = commands.add_parser("send")
    send.add_argument("tenant_id", type=int)
    send.add_argument("sample_key")

    delete = commands.add_parser("delete")
    delete.add_argument("tenant_id", type=int)

    commands.add_parser("delete-expired", help="delete expired sandboxes and old usage counters")

    args = parser.parse_args()
    settings = load_settings()
    pack = get_pack(settings.business_pack)
    now = datetime.now(UTC)

    if args.command == "create":
        with connect(settings.database_url) as conn:
            tenant = create_sandbox(conn, pack, args.name, now, args.hours)
        expires = tenant.expires_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M") if tenant.expires_at else ""
        print(f"sandbox {tenant.id} created: pack {pack.name}, {len(pack.products)} products, expires {expires} UTC")
        return 0

    if args.command == "samples":
        for sample in pack.samples:
            print(f"{sample.key} | {sample.sender} | {sample.subject}")
        return 0

    if args.command == "send":
        with connect(settings.database_url) as conn:
            tenant = get_tenant(conn, args.tenant_id)
            if tenant is None or tenant.expires_at is None:
                print(f"tenant {args.tenant_id} is not a sandbox")
                return 1
            sample = next((item for item in pack.samples if item.key == args.sample_key), None)
            if sample is None:
                print(f"unknown sample {args.sample_key}; see: scripts/sandbox.py samples")
                return 1
            result = ingest_email(
                conn,
                LocalStorage(settings.storage_dir),
                args.tenant_id,
                build_sample_eml(pack, sample, now),
            )
        print(f"{result.status} email id {result.email_id}")
        return 0

    if args.command == "delete":
        checkpointer = open_checkpointer(settings.database_url)
        try:
            with connect(settings.database_url) as conn:
                try:
                    delete_sandbox(conn, checkpointer, args.tenant_id)
                except ValueError as error:
                    print(error)
                    return 1
        finally:
            checkpointer.conn.close()
        print(f"deleted sandbox {args.tenant_id}")
        return 0

    checkpointer = open_checkpointer(settings.database_url)
    try:
        with connect(settings.database_url) as conn:
            deleted = delete_expired_sandboxes(conn, checkpointer, now)
            old_counters = usage.delete_old(conn, now)  # the hashed IPs go with them
    finally:
        checkpointer.conn.close()
    print(f"deleted {len(deleted)} expired sandbox(es): {deleted}; {old_counters} old usage counter(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
