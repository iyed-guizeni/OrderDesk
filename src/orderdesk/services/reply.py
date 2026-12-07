from typing import Literal

import psycopg
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from langsmith import Client
from pydantic import BaseModel, ConfigDict

from orderdesk.db import audit, client_replies, email_workflows, events
from orderdesk.domain.reply import ReplyDecision, ReplyDraft
from orderdesk.services.review import as_model, pending_interrupt
from orderdesk.tracing import workflow_trace
from orderdesk.workflow.events import stream_graph


class ReplyResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["sent", "discarded", "asked_again", "not_waiting"]
    errors: list[str] = []
    body: str | None = None
    finished_earlier_decision: bool = False


def submit_reply(
    graph: CompiledStateGraph,
    conn: psycopg.Connection,
    tenant_id: int,
    email_id: int,
    decision: dict,
    tracing_client: Client | None = None,
) -> ReplyResult:
    if not client_replies.claim(conn, tenant_id, email_id):
        return ReplyResult(outcome="not_waiting")
    run = email_workflows.get(conn, tenant_id, email_id)
    if run is None:
        client_replies.release(conn, tenant_id, email_id)
        raise LookupError(f"workflow for email {email_id} not found for tenant {tenant_id}")
    config = {
        "configurable": {"thread_id": run.thread_id},
        "run_name": "orderdesk_reply",
        "metadata": {
            "tenant_id": tenant_id,
            "email_id": email_id,
            "trace_id": str(run.trace_id) if run.trace_id else None,
        },
    }
    snapshot = graph.get_state(config)
    pending = pending_interrupt(snapshot)
    finished_earlier = True
    try:
        if pending is not None and pending.get("kind") == "reply":
            with workflow_trace(tracing_client):
                stream_graph(graph, Command(resume=decision), config, events.make_sink(conn, tenant_id, email_id))
            finished_earlier = False
    except Exception:
        client_replies.release(conn, tenant_id, email_id)
        raise

    final = graph.get_state(config)
    after = pending_interrupt(final)
    if after is not None and after.get("kind") == "reply":
        client_replies.release(conn, tenant_id, email_id)
        return ReplyResult(outcome="asked_again", errors=list(after.get("errors", [])))

    applied = as_model(ReplyDecision, final.values.get("reply_decision"))
    draft = as_model(ReplyDraft, final.values.get("reply_draft"))
    if applied is None or draft is None:
        client_replies.release(conn, tenant_id, email_id)
        raise RuntimeError("the reply gate finished without a decision")
    if applied.action == "send":
        body = applied.text if applied.text is not None else draft.body
        with conn.transaction():
            client_replies.finish(conn, tenant_id, email_id, "sent", applied.reviewer, body)
            details = {"edited": applied.text is not None, "language": draft.language}
            audit.record(conn, tenant_id, email_id, applied.reviewer, applied.role, "reply_sent", details)
        return ReplyResult(outcome="sent", body=body, finished_earlier_decision=finished_earlier)
    with conn.transaction():
        client_replies.finish(conn, tenant_id, email_id, "discarded", applied.reviewer, None)
        audit.record(conn, tenant_id, email_id, applied.reviewer, applied.role, "reply_discarded")
    return ReplyResult(outcome="discarded", finished_earlier_decision=finished_earlier)
