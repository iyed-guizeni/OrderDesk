"""List, inspect and submit decisions for workflows waiting on human review."""

import argparse
from pathlib import Path

from langchain_core.tracers.langchain import wait_for_all_tracers

from orderdesk.catalogue.backends import open_erp_backend
from orderdesk.config import load_settings
from orderdesk.db import client_replies
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.db.email_workflows import get as get_workflow
from orderdesk.db.email_workflows import list_waiting_review
from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.profiles.packs import get_pack
from orderdesk.services.reply import submit_reply
from orderdesk.services.review import parse_changes, pending_draft, submit_review
from orderdesk.storage import LocalStorage
from orderdesk.tracing import make_tracing_client, workflow_tracing_enabled
from orderdesk.workflow.app import build_app_graph


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list emails waiting for review")

    show = commands.add_parser("show", help="show a draft and current review errors")
    show.add_argument("email_id", type=int)

    approve = commands.add_parser("approve", help="approve a draft, optionally editing lines")
    approve.add_argument("email_id", type=int)
    approve.add_argument("--reviewer", required=True)
    approve.add_argument("--code", action="append", default=[])
    approve.add_argument("--qty", action="append", default=[])
    approve.add_argument("--remove", action="append", default=[])

    reject = commands.add_parser("reject", help="reject a draft")
    reject.add_argument("email_id", type=int)
    reject.add_argument("--reviewer", required=True)
    reject.add_argument("--comment")
    reject.add_argument("--reason", required=True, choices=["duplicate", "not_an_order", "cannot_fulfil", "other"])
    reject.add_argument("--notify", action=argparse.BooleanOptionalAction, default=None)  # also adds --no-notify

    commands.add_parser("replies", help="list replies waiting for send or discard")

    reply_show = commands.add_parser("reply-show", help="show a reply draft or sent text")
    reply_show.add_argument("email_id", type=int)

    send = commands.add_parser("send", help="send a waiting reply")
    send.add_argument("email_id", type=int)
    send.add_argument("--reviewer", required=True)
    send.add_argument("--text-file", type=Path)

    discard = commands.add_parser("discard", help="discard a waiting reply")
    discard.add_argument("email_id", type=int)
    discard.add_argument("--reviewer", required=True)
    return parser


def _show_draft(graph, conn, drafts: PostgresDrafts | None, backend_name: str, tenant_id: int, email_id: int) -> int:
    run = get_workflow(conn, tenant_id, email_id)
    if run is not None and run.status == "approved" and run.erp_quotation_id is not None:
        if backend_name == "odoo":
            print(f"Email {email_id} | quotation {run.erp_quotation_id} (Odoo) | status {run.status}")
            return 0
        if drafts is None:
            return 1
        stored = drafts.get_quotation(run.erp_quotation_id)
        if stored is not None:
            request, state = stored
            print(f"Email {email_id} | quotation {run.erp_quotation_id} | state {state}")
            for position, line in enumerate(request.lines):
                print(f"  line {position}: {line.code} | qty {line.quantity} | unit price {line.unit_price}")
            return 0

    pending = pending_draft(graph, conn, tenant_id, email_id)
    if pending is None:
        print(f"Email {email_id} has no pending draft; a decision was already given.")
        return 1
    draft, errors = pending
    print(f"Email {email_id} | PO: {draft.po_number or '(none)'} | total: {draft.total:.2f}")
    for line in draft.lines:
        code = line.product.code if line.product is not None else "(unresolved)"
        print(
            f"  line {line.line_index}: {line.raw_text} | {code} | "
            f"qty {line.quantity} {line.unit or ''} | unit price {line.unit_price} | "
            f"line total {line.line_total} | issues {', '.join(line.issues) or 'none'}"
        )
    for issue in draft.order_issues:
        print(f"  order issue: {issue.detail}")
    for error in errors:
        print(f"  review error: {error}")
    return 0


def _show_reply(conn, tenant_id: int, email_id: int) -> int:
    reply = client_replies.get(conn, tenant_id, email_id)
    if reply is None:
        print(f"Email {email_id} has no reply.")
        return 1
    print(f"Email {email_id} | {reply.kind} | {reply.language} | drafted by {reply.drafted_by} | status {reply.status}")
    print(f"Subject: {reply.subject}")
    print()
    print(reply.final_body if reply.status == "sent" and reply.final_body is not None else reply.draft_body)
    return 0


def main() -> int:
    parser = _parser()
    args = parser.parse_args()
    changes: list[dict] = []
    if args.command == "approve":
        try:
            changes = parse_changes(args.code, args.qty, args.remove)
        except ValueError as error:
            parser.error(str(error))

    settings = load_settings()
    storage = LocalStorage(settings.storage_dir)
    checkpointer = open_checkpointer(settings.database_url)
    adapter_conn = connect(settings.database_url)
    tracing_client = make_tracing_client() if workflow_tracing_enabled() else None
    backend = None
    try:
        backend = open_erp_backend(settings, adapter_conn)
        pack = get_pack(settings.business_pack)
        drafts = backend.writer if isinstance(backend.writer, PostgresDrafts) else None
        synonyms = PostgresSynonyms(adapter_conn, settings.tenant_id)
        graph = build_app_graph(
            storage,
            backend.catalogue,
            checkpointer,
            backend.writer,
            synonyms,
            profile=pack.profile,
        )
        with connect(settings.database_url) as conn:
            if args.command == "list":
                runs = list_waiting_review(conn, settings.tenant_id)
                if not runs:
                    print("No emails are waiting for review.")
                for run in runs:
                    print(f"email {run.email_id} | status {run.status} | since {run.created_at}")
                return 0

            if args.command == "show":
                return _show_draft(graph, conn, drafts, backend.name, settings.tenant_id, args.email_id)

            if args.command == "replies":
                replies = client_replies.list_waiting(conn, settings.tenant_id)
                if not replies:
                    print("No replies are waiting.")
                for reply in replies:
                    print(
                        f"email {reply.email_id} | {reply.kind} | {reply.language} | "
                        f"drafted by {reply.drafted_by} | since {reply.created_at}"
                    )
                return 0

            if args.command == "reply-show":
                return _show_reply(conn, settings.tenant_id, args.email_id)

            if args.command in {"send", "discard"}:
                if args.command == "send":
                    decision = {"action": "send", "reviewer": args.reviewer}
                    if args.text_file is not None:
                        try:
                            decision["text"] = args.text_file.read_text(encoding="utf-8").rstrip("\n")
                        except OSError as error:
                            parser.error(str(error))
                else:
                    decision = {"action": "discard", "reviewer": args.reviewer}
                result = submit_reply(graph, conn, settings.tenant_id, args.email_id, decision, tracing_client)
                print(result.outcome)
                for error in result.errors:
                    print(f"  {error}")
                return 0 if result.outcome in {"sent", "discarded"} else 1

            if args.command == "approve":
                decision = {"action": "approve", "reviewer": args.reviewer, "changes": changes}
            else:
                decision = {
                    "action": "reject",
                    "reviewer": args.reviewer,
                    "comment": args.comment,
                    "reason": args.reason,
                }
                if args.notify is not None:
                    decision["notify_client"] = args.notify

            result = submit_review(graph, conn, settings.tenant_id, args.email_id, decision, tracing_client)
            if result.finished_earlier_decision:
                print("finished the earlier decision; your new answer was not used")
            print(result.outcome)
            for error in result.errors:
                print(f"  {error}")
            if result.erp_quotation_id is not None:
                print(f"Draft quotation: {result.erp_quotation_id}")
            if result.reply_waiting:
                print(f"reply waiting: scripts/review.py reply-show {args.email_id}")
            return 0 if result.outcome in {"approved", "rejected"} else 1
    finally:
        if backend is not None:
            backend.close()
        adapter_conn.close()
        checkpointer.conn.close()
        if tracing_client is not None:
            wait_for_all_tracers()


if __name__ == "__main__":
    raise SystemExit(main())
