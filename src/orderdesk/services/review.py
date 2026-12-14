"""Claim and resume a workflow paused for human review."""

import math
from typing import Literal

import psycopg
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from langsmith import Client
from pydantic import BaseModel, ConfigDict

from orderdesk.checks.review_outcome import review_outcome
from orderdesk.db import audit, client_replies, email_workflows, events, review_outcomes
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.reply import ReplyDraft
from orderdesk.domain.resolution import ResolvedOrder
from orderdesk.domain.review import ReviewDecision
from orderdesk.jobs.queue import SEND_FEEDBACK, enqueue
from orderdesk.tracing import workflow_trace
from orderdesk.workflow.events import stream_graph


def parse_changes(codes: list[str], qtys: list[str], removes: list[str]) -> list[dict]:
    """Parse CLI line edits into zero-based workflow changes without partial results."""
    changes: dict[int, dict] = {}

    def parse_assignment(value: str, option: str) -> tuple[int, str]:
        index_text, separator, replacement = value.partition("=")
        if not separator or not index_text.strip() or not replacement.strip():
            raise ValueError(f"{option} expects INDEX=VALUE")
        try:
            index = int(index_text)
        except ValueError as exc:
            raise ValueError(f"{option} line index must be a non-negative integer: {index_text!r}") from exc
        if index < 0:
            raise ValueError(f"{option} line index must be non-negative")
        return index, replacement.strip()

    for value in codes:
        index, code = parse_assignment(value, "--code")
        change = changes.setdefault(index, {"line_index": index})
        if "code" in change:
            raise ValueError(f"--code was supplied more than once for line {index}")
        change["code"] = code

    for value in qtys:
        index, quantity_text = parse_assignment(value, "--qty")
        try:
            quantity = float(quantity_text)
        except ValueError as exc:
            raise ValueError(f"--qty for line {index} must be a number: {quantity_text!r}") from exc
        if not math.isfinite(quantity) or quantity <= 0:
            raise ValueError(f"--qty for line {index} must be a finite number greater than 0")
        change = changes.setdefault(index, {"line_index": index})
        if "quantity" in change:
            raise ValueError(f"--qty was supplied more than once for line {index}")
        change["quantity"] = quantity

    for value in removes:
        try:
            index = int(value)
        except ValueError as exc:
            raise ValueError(f"--remove expects a non-negative line index: {value!r}") from exc
        if index < 0:
            raise ValueError("--remove line index must be non-negative")
        change = changes.setdefault(index, {"line_index": index})
        if len(change) > 1:
            raise ValueError(f"--remove cannot be combined with --code or --qty for line {index}")
        if change.get("remove"):
            raise ValueError(f"--remove was supplied more than once for line {index}")
        change["remove"] = True

    return [changes[index] for index in sorted(changes)]


class ReviewResult(BaseModel):
    """Outcome of submitting one review decision."""

    model_config = ConfigDict(frozen=True)

    outcome: Literal["approved", "rejected", "submitted", "asked_again", "not_waiting"]
    errors: list[str] = []
    erp_quotation_id: str | None = None
    finished_earlier_decision: bool = False
    reply_waiting: bool = False
    submitted_by: str | None = None  # set when the changes now wait for someone else's approval


def pending_interrupt(snapshot) -> dict | None:
    """The value of the first pending interrupt (payloads are dicts with a kind)."""
    for task in snapshot.tasks:
        for item in task.interrupts:
            value = item.value
            if isinstance(value, dict) and "kind" not in value and "draft" in value:
                return {**value, "kind": "review"}  # a review paused before replies existed had no "kind"
            return value
    return None


def as_model(model: type[BaseModel], value):
    return model.model_validate(value) if isinstance(value, dict) else value


def pending_review(
    graph: CompiledStateGraph,
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
) -> tuple[DraftOrder, list[str], dict | None] | None:
    """Read the draft, the latest validation errors and, for an amendment or a cancellation, the change
    (kind, order, found_by, evidence) from a waiting checkpoint."""
    run = email_workflows.get(conn, tenant_id, email_id)
    if run is None or run.status != "waiting_review":
        return None

    snapshot = graph.get_state({"configurable": {"thread_id": run.thread_id}})
    payload = pending_interrupt(snapshot)
    if payload is None or payload.get("kind") != "review":
        return None
    draft_data = payload.get("draft")
    if draft_data is None:
        return None
    draft = DraftOrder.model_validate(draft_data)
    return draft, list(payload.get("errors", [])), payload.get("change")


def pending_draft(
    graph: CompiledStateGraph,
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
) -> tuple[DraftOrder, list[str]] | None:
    """Read the draft and latest validation errors from a waiting checkpoint."""
    pending = pending_review(graph, conn, tenant_id, email_id)
    return None if pending is None else (pending[0], pending[1])


def submit_review(
    graph: CompiledStateGraph,
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    decision: dict,
    tracing_client: Client | None = None,
) -> ReviewResult:
    """Atomically claim and resume a pending review; restore waiting status if resume raises."""
    run = email_workflows.claim_for_review(conn, tenant_id, email_id)
    if run is None:
        return ReviewResult(outcome="not_waiting")
    reviewer = decision.get("reviewer") if isinstance(decision.get("reviewer"), str) else None
    role = decision.get("role") if isinstance(decision.get("role"), str) else None
    config = {
        "configurable": {"thread_id": run.thread_id},
        "run_name": "orderdesk_review",
        "metadata": {
            "tenant_id": tenant_id,
            "email_id": email_id,
            "trace_id": str(run.trace_id) if run.trace_id else None,
        },
    }

    snapshot = graph.get_state(config)
    pending = pending_interrupt(snapshot)
    finished_earlier = True
    sink = events.make_sink(conn, tenant_id, email_id)
    try:
        if pending is not None and pending.get("kind") == "review":
            with workflow_trace(tracing_client):
                stream_graph(graph, Command(resume=decision), config, sink)
            finished_earlier = False
        elif pending is None and snapshot.next:
            with workflow_trace(tracing_client):
                stream_graph(graph, None, config, sink)
    except Exception:
        email_workflows.finish_review(conn, tenant_id, email_id, "waiting_review", reviewer, None)
        raise

    final = graph.get_state(config)
    after = pending_interrupt(final)
    if after is not None and after.get("kind") == "review":  # still waiting: submitted, or refused
        errors = list(after.get("errors", []))
        submitted_by = after.get("submitted_by")
        submitted = decision.get("action") == "submit" and not errors and not finished_earlier
        with conn.transaction():
            email_workflows.finish_review(conn, tenant_id, email_id, "waiting_review", reviewer, None, submitted_by)
            if not finished_earlier and reviewer is not None:
                if submitted:
                    details = {"total": after["draft"]["total"], "changes": len(decision.get("changes") or [])}
                    audit.record(conn, tenant_id, email_id, reviewer, role, "submitted", details)
                else:
                    details = {"attempted": decision.get("action"), "errors": errors}
                    audit.record(conn, tenant_id, email_id, reviewer, role, "refused", details)
        if submitted:
            return ReviewResult(outcome="submitted", submitted_by=submitted_by)
        return ReviewResult(outcome="asked_again", errors=errors)

    values = final.values
    draft = as_model(DraftOrder, values.get("draft_order"))
    approved = as_model(DraftOrder, values.get("approved_order"))
    resolved = as_model(ResolvedOrder, values.get("resolved_order"))
    applied = as_model(ReviewDecision, values.get("review_decision"))
    if draft is None or applied is None:
        raise RuntimeError("review completed without a draft or a decision")

    reply = ReplyDraft.model_validate(after["reply"]) if after is not None and after.get("kind") == "reply" else None
    outcome = review_outcome(draft, approved, resolved, applied)
    status = "approved" if approved is not None else "rejected"
    quotation_id = values.get("erp_quotation_id") if approved is not None else None
    with conn.transaction():
        review_outcomes.record(conn, tenant_id, email_id, run.trace_id, applied.reviewer, outcome)
        email_workflows.finish_review(conn, tenant_id, email_id, status, applied.reviewer, quotation_id)
        audit.record(
            conn,
            tenant_id,
            email_id,
            applied.reviewer,
            applied.role,
            status,
            {
                "total": approved.total if approved is not None else None,
                "changes": len(applied.changes),
                "reason": applied.reason,
                "quotation": quotation_id,
                "change": values.get("change_kind"),  # amend | cancel for a change to an existing draft
            },
        )
        enqueue(conn, tenant_id, email_id, kind=SEND_FEEDBACK)
        if reply is not None:
            client_replies.create_waiting(conn, tenant_id, email_id, reply)
    return ReviewResult(
        outcome=status,
        erp_quotation_id=quotation_id,
        finished_earlier_decision=finished_earlier,
        reply_waiting=reply is not None,
    )
