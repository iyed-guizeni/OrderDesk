"""The visitor API (ADR 36): anonymous sandboxes, the simulated client mailbox, review and reply gates, the ERP view.

Security rule: the tenant comes ONLY from the session cookie, never from the URL or the body.
Endpoints are plain `def`: FastAPI runs them in a thread pool, so blocking database and LLM calls are fine.
"""

import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langsmith import Client

from orderdesk.api.captcha import CaptchaCheck, captcha_off
from orderdesk.api.event_stream import SSE_MAX_SECONDS, event_stream, last_event_id
from orderdesk.api.schemas import (
    MAX_EMAIL_BODY_CHARS,
    MAX_SUBJECT_CHARS,
    ApproveIn,
    CreateSandboxIn,
    DiscardReplyIn,
    PersonaKey,
    RejectIn,
    SendEmailIn,
    SendReplyIn,
)
from orderdesk.api.session import COOKIE_NAME, hash_token, looks_like_token, new_token
from orderdesk.checks.approval import FOUR_EYES_ABOVE
from orderdesk.config import Settings
from orderdesk.db import audit, client_replies, email_workflows, tenants, usage
from orderdesk.db.connection import connect
from orderdesk.db.demo_erp import PostgresDemoErp
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.db.email_list import list_emails
from orderdesk.db.email_workflows import list_waiting_review
from orderdesk.db.tenant_scope import scope_to_tenant
from orderdesk.db.tenants import Tenant
from orderdesk.domain.pack import BusinessPack
from orderdesk.intake.service import ingest_email
from orderdesk.llm.client import AllProvidersFailed, DailyLimitReached
from orderdesk.observability.ids import add_ids, open_request_scope
from orderdesk.profiles.packs import get_pack
from orderdesk.profiles.personas import DEMO_PERSONAS
from orderdesk.services.quotas import IpHasher, llm_budget_left, utc_day
from orderdesk.services.reply import submit_reply
from orderdesk.services.review import pending_review, submit_review
from orderdesk.services.sandbox import (
    SANDBOX_HOURS,
    ThreadDeleter,
    build_eml,
    build_sample_eml,
    create_sandbox,
    delete_sandbox,
)
from orderdesk.storage import Storage
from orderdesk.workflow.tenant_graph import GraphOpener

log = logging.getLogger(__name__)

SANDBOX_NAME = "Sandbox"
ERP_LIST_LIMIT = 50


@dataclass(frozen=True)
class ApiContext:
    """Everything the API needs, built once at start-up (scripts/run_api.py) or by a test."""

    settings: Settings
    pack: BusinessPack  # the pack new sandboxes are created from
    storage: Storage
    checkpointer: ThreadDeleter
    open_graph: GraphOpener
    tracing_client: Client | None = None
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    sandbox_hours: int = SANDBOX_HOURS
    sse_max_seconds: float = SSE_MAX_SECONDS
    captcha: CaptchaCheck = captcha_off
    hash_ip: IpHasher = field(default_factory=lambda: IpHasher(None))
    frontend_dir: Path | None = None  # the built page (frontend/dist) to serve; None = Vite serves it (dev)
    version: str | None = None  # the git commit running (Render's RENDER_GIT_COMMIT); None on a PC


def _context(request: Request) -> ApiContext:
    return request.app.state.context


Ctx = Annotated[ApiContext, Depends(_context)]


def get_conn(context: Ctx) -> Iterator[psycopg.Connection]:
    """One connection per request (a later batch can swap in a pool)."""
    conn = connect(context.settings.database_url)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


def _session_tenant(request: Request, conn: psycopg.Connection, now: datetime) -> Tenant | None:
    token = request.cookies.get(COOKIE_NAME)
    if not looks_like_token(token):
        return None
    tenant = tenants.find_by_token_hash(conn, hash_token(token))
    if tenant is None or tenant.expires_at is None or tenant.expires_at <= now:
        return None
    return tenant


def current_sandbox(
    request: Request,
    conn: Conn,
    context: Ctx,
) -> Tenant:
    tenant = _session_tenant(request, conn, context.clock())
    if tenant is None:
        raise HTTPException(status_code=401, detail="no sandbox for this browser, or it expired: create one")
    add_ids(tenant_id=tenant.id)  # on every error report and log line of this request
    # Row-Level Security: from here on, this request's connection sees only this sandbox's rows (migration 0015).
    # FastAPI gives the endpoint this same connection (dependencies are cached per request).
    scope_to_tenant(conn, tenant.id)
    return tenant


Sandbox = Annotated[Tenant, Depends(current_sandbox)]


def _email_id(email_id: int) -> int:
    """The email in the URL, added to this request's IDs (a plain int for the endpoint)."""
    add_ids(email_id=email_id)
    return email_id


EmailId = Annotated[int, Depends(_email_id)]


def _set_cookie(response: Response, token: str, max_age: int) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=max_age,
        httponly=True,  # page scripts cannot read it (an XSS cannot steal the sandbox)
        secure=True,  # HTTPS only (browsers treat http://localhost as secure, so local dev still works)
        samesite="lax",  # not sent on cross-site POSTs (CSRF)
        path="/",
    )


def _sandbox_out(tenant: Tenant) -> dict:
    pack = get_pack(tenant.pack)
    return {"id": tenant.id, "pack": tenant.pack, "mailbox": pack.mailbox, "expires_at": tenant.expires_at}


def _acting(persona: PersonaKey) -> dict:
    """Who decides: the persona the visitor acts as (role switcher). The rules on it are checked in the workflow."""
    acting = DEMO_PERSONAS[persona]
    return {"reviewer": acting.name, "role": acting.role, "approval_limit": acting.approval_limit}


def _role(persona: PersonaKey) -> dict:
    """A reply decision has no approval limit: just who and in which role."""
    acting = DEMO_PERSONAS[persona]
    return {"reviewer": acting.name, "role": acting.role}


router = APIRouter(prefix="/api")


@router.get("/health")
def health(context: Ctx) -> JSONResponse:
    """Is the API up, and does the database answer? Used by Render, the deploy check and the keep-alive ping.

    Public on purpose (no sandbox needed). Online it also names the git commit running, so the deploy workflow knows
    when the NEW version answers (not the old one still running during the switch). Never any error text.
    """
    try:
        with connect(context.settings.database_url) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        return JSONResponse(status_code=503, content={"status": "database unavailable"})
    if context.version is None:
        return JSONResponse(content={"status": "ok"})
    return JSONResponse(content={"status": "ok", "version": context.version})


@router.get("/config")
def config(context: Ctx) -> dict:
    """Public settings the page needs before any sandbox exists. The Turnstile site key is public by design;
    None means the captcha is off (local development). The product page's links and legal notice come from
    configuration, so no personal detail is written in the code; None hides that link or line."""
    settings = context.settings
    return {
        "turnstile_site_key": settings.turnstile_site_key,
        "max_subject_chars": MAX_SUBJECT_CHARS,
        "max_email_chars": MAX_EMAIL_BODY_CHARS,
        "contact_linkedin_url": settings.contact_linkedin_url,
        "source_code_url": settings.source_code_url,
        "publisher_name": settings.publisher_name,
        "hosting_provider": settings.hosting_provider,
    }


@router.post("/sandboxes", status_code=201)
def create(
    request: Request,
    response: Response,
    conn: Conn,
    context: Ctx,
    body: CreateSandboxIn | None = None,
) -> dict:
    """Create this browser's sandbox; if it already has a live one, return it (one sandbox per browser).
    A new one needs a passed captcha, and each IP gets only a few per day."""
    now = context.clock()
    existing = _session_tenant(request, conn, now)
    if existing is not None:
        response.status_code = 200
        return _sandbox_out(existing)
    ip = request.client.host if request.client is not None else None
    if not context.captcha(body.captcha if body is not None else None, ip):
        raise HTTPException(status_code=403, detail="the captcha was not passed: try again")
    day = utc_day(now)
    limit = context.settings.sandboxes_per_ip_per_day
    if not usage.take(conn, "sandboxes_per_ip", context.hash_ip(ip or "unknown", day), limit, day):
        raise HTTPException(status_code=429, detail=f"at most {limit} new sandboxes per day from one network")
    token = new_token()
    tenant = create_sandbox(
        conn,
        context.pack,
        SANDBOX_NAME,
        now,
        context.sandbox_hours,
        token_hash=hash_token(token),
    )
    add_ids(tenant_id=tenant.id)
    _set_cookie(response, token, int(timedelta(hours=context.sandbox_hours).total_seconds()))
    return _sandbox_out(tenant)


@router.get("/sandbox")
def show(tenant: Sandbox) -> dict:
    return _sandbox_out(tenant)


@router.delete("/sandbox", status_code=204)
def delete(
    response: Response,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
) -> None:
    delete_sandbox(conn, context.checkpointer, tenant.id)
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="lax")


@router.get("/personas")
def personas(tenant: Sandbox) -> dict:
    """The demo personas the visitor can act as, and the four-eyes threshold (for the role switcher)."""
    return {
        "personas": [persona.model_dump() for persona in DEMO_PERSONAS.values()],
        "four_eyes_above": FOUR_EYES_ABOVE,
    }


@router.get("/samples")
def samples(tenant: Sandbox) -> list[dict]:
    return [
        {
            "key": sample.key,
            "language": sample.language,
            "sender_name": sample.sender_name,
            "sender": sample.sender,
            "subject": sample.subject,
            "body": sample.body,
        }
        for sample in get_pack(tenant.pack).samples
    ]


@router.get("/customers")
def customers(tenant: Sandbox) -> list[dict]:
    """The clients the visitor can play when writing a free-text email."""
    return [{"email": email, "name": customer.name} for email, customer in get_pack(tenant.pack).customers.items()]


@router.post("/mailbox/send", status_code=202)
def send_email(
    body: SendEmailIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
) -> dict:
    """The visitor, playing a client, emails the company. The worker then runs the workflow."""
    pack = get_pack(tenant.pack)
    now = context.clock()
    settings = context.settings
    if not llm_budget_left(conn, settings.llm_calls_per_day, now):
        raise HTTPException(status_code=503, detail="the demo is busy today: come back tomorrow")
    limit = settings.emails_per_sandbox_per_day
    if not usage.take(conn, "emails_per_sandbox", str(tenant.id), limit, utc_day(now)):
        raise HTTPException(status_code=429, detail=f"at most {limit} emails per sandbox per day")
    if body.sample is not None:
        sample = next((item for item in pack.samples if item.key == body.sample), None)
        if sample is None:
            raise HTTPException(status_code=404, detail=f"unknown sample {body.sample}")
        raw = build_sample_eml(pack, sample, now)
    else:
        customer = pack.customers.get(body.sender or "")
        if customer is None:
            raise HTTPException(status_code=422, detail="the sender must be one of the sandbox's clients")
        raw = build_eml(pack, customer.name, body.sender, body.subject, body.body, now)
    result = ingest_email(conn, context.storage, tenant.id, raw)
    add_ids(email_id=result.email_id)
    if result.status == "rejected":
        raise HTTPException(status_code=422, detail="the email could not be read")
    return {"email_id": result.email_id, "status": result.status}


@router.get("/emails")
def emails(tenant: Sandbox, conn: Conn) -> list[dict]:
    return [summary.model_dump() for summary in list_emails(conn, tenant.id)]


@router.get("/reviews")
def reviews(tenant: Sandbox, conn: Conn) -> list[dict]:
    return [
        {"email_id": run.email_id, "status": run.status, "since": run.created_at, "submitted_by": run.submitted_by}
        for run in list_waiting_review(conn, tenant.id)
    ]


@router.get("/reviews/{email_id}")
def review(
    email_id: EmailId,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
) -> dict:
    opened = context.open_graph(conn, tenant.id)
    try:
        pending = pending_review(opened.graph, conn, tenant.id, email_id)
    finally:
        opened.close()
    if pending is None:
        raise HTTPException(status_code=404, detail=f"email {email_id} is not waiting for review")
    draft, errors, change = pending
    run = email_workflows.get(conn, tenant.id, email_id)
    return {
        "email_id": email_id,
        "draft": draft.model_dump(mode="json"),
        "errors": errors,
        "submitted_by": run.submitted_by if run is not None else None,
        "change": change,  # amendment or cancellation of an existing draft: {kind, order, found_by, evidence}
    }


@router.get("/reviews/{email_id}/audit")
def review_audit(email_id: EmailId, tenant: Sandbox, conn: Conn) -> list[dict]:
    """Who submitted, approved, rejected or was refused, and when (the audit trail of one email)."""
    return [event.model_dump() for event in audit.list_for_email(conn, tenant.id, email_id)]


def _decide_review(conn: psycopg.Connection, context: ApiContext, tenant: Tenant, email_id: int, decision: dict):
    opened = context.open_graph(conn, tenant.id)
    try:
        result = submit_review(opened.graph, conn, tenant.id, email_id, decision, context.tracing_client)
    finally:
        opened.close()
    if result.outcome == "not_waiting":
        raise HTTPException(status_code=409, detail=f"email {email_id} is not waiting for review")
    if result.outcome == "asked_again":
        return JSONResponse(status_code=422, content={"outcome": result.outcome, "errors": result.errors})
    return result.model_dump()


@router.post("/reviews/{email_id}/approve")
def approve(
    email_id: EmailId,
    body: ApproveIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
):
    return _decide_review(conn, context, tenant, email_id, _changes_decision("approve", body))


@router.post("/reviews/{email_id}/submit")
def submit(
    email_id: EmailId,
    body: ApproveIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
):
    """Keep the changes and leave the draft waiting for someone else's approval (approval limit, four-eyes)."""
    return _decide_review(conn, context, tenant, email_id, _changes_decision("submit", body))


def _changes_decision(action: str, body: ApproveIn) -> dict:
    changes = [change.model_dump(exclude_defaults=True) for change in body.changes]
    return {"action": action, **_acting(body.persona), "changes": changes}


@router.post("/reviews/{email_id}/reject")
def reject(
    email_id: EmailId,
    body: RejectIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
):
    decision = {"action": "reject", **_acting(body.persona), "reason": body.reason, "comment": body.comment}
    if body.notify_client is not None:
        decision["notify_client"] = body.notify_client
    return _decide_review(conn, context, tenant, email_id, decision)


@router.get("/replies")
def replies(tenant: Sandbox, conn: Conn) -> list[dict]:
    return [reply.model_dump() for reply in client_replies.list_waiting(conn, tenant.id)]


@router.get("/replies/{email_id}")
def reply(
    email_id: EmailId,
    tenant: Sandbox,
    conn: Conn,
) -> dict:
    stored = client_replies.get(conn, tenant.id, email_id)
    if stored is None:
        raise HTTPException(status_code=404, detail=f"email {email_id} has no reply")
    return stored.model_dump()


def _decide_reply(conn: psycopg.Connection, context: ApiContext, tenant: Tenant, email_id: int, decision: dict):
    opened = context.open_graph(conn, tenant.id)
    try:
        result = submit_reply(opened.graph, conn, tenant.id, email_id, decision, context.tracing_client)
    finally:
        opened.close()
    if result.outcome == "not_waiting":
        raise HTTPException(status_code=409, detail=f"email {email_id} has no reply waiting")
    if result.outcome == "asked_again":
        return JSONResponse(status_code=422, content={"outcome": result.outcome, "errors": result.errors})
    return result.model_dump()


@router.post("/replies/{email_id}/send")
def send_reply(
    email_id: EmailId,
    body: SendReplyIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
):
    decision = {"action": "send", **_role(body.persona)}
    if body.text is not None:
        decision["text"] = body.text
    return _decide_reply(conn, context, tenant, email_id, decision)


@router.post("/replies/{email_id}/discard")
def discard_reply(
    email_id: EmailId,
    body: DiscardReplyIn,
    tenant: Sandbox,
    conn: Conn,
    context: Ctx,
):
    return _decide_reply(conn, context, tenant, email_id, {"action": "discard", **_role(body.persona)})


@router.get("/erp/quotations")
def quotations(tenant: Sandbox, conn: Conn) -> list[dict]:
    """The sandbox's demo ERP: draft quotations written after an approval."""
    names = {customer.id: customer.name for customer in get_pack(tenant.pack).customers.values()}
    erp = PostgresDemoErp(conn, tenant.id)
    result = []
    for quotation_id, request, state in PostgresDrafts(conn, tenant.id).list_quotations(ERP_LIST_LIMIT):
        lines = []
        for line in request.lines:
            product = erp.get_product(line.code)
            lines.append(
                {
                    "code": line.code,
                    "name": product.name if product is not None else None,
                    "finish": product.finish if product is not None else None,
                    "quantity": line.quantity,
                    "unit_price": line.unit_price,
                }
            )
        total = sum(line["quantity"] * line["unit_price"] for line in lines if line["unit_price"] is not None)
        result.append(
            {
                "id": quotation_id,
                "state": state,
                "customer": names.get(request.customer_id),
                "client_ref": request.client_ref,
                "lines": lines,
                "total": round(total, 2),
            }
        )
    return result


@router.get("/events")
def stream_events(request: Request, tenant: Sandbox, context: Ctx, after: int = Query(0, ge=0)) -> StreamingResponse:
    """Live workflow events of this sandbox (SSE): replays what the browser missed, then pushes new ones."""
    start = last_event_id(request.headers.get("last-event-id"), after)
    return StreamingResponse(
        event_stream(context.settings.database_url, tenant.id, start, context.sse_max_seconds),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _llm_busy(_request: Request, _error: AllProvidersFailed) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "the demo is busy, try again in a minute"})


def _llm_limit(_request: Request, _error: DailyLimitReached) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "the demo is busy today: come back tomorrow"})


NOT_LOGGED = frozenset({"/api/health"})  # Render and the keep-alive ping call it every few seconds


class RequestIds:
    """Give each HTTP request its IDs scope (observability step 0), send the request id back as X-Request-ID, and
    log one line per API request (step A1).

    The line replaces uvicorn's access log (off in run_api.py), which writes the visitor's IP: ours has the method,
    the path (never the query string), the status and the time taken, plus the IDs. Only /api/ paths: the page's
    files are not worth a line each.

    Plain ASGI rather than @app.middleware("http"): it never touches the response body, so the SSE stream flows
    through it untouched (its line comes when the stream ends)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = open_request_scope()
        start = time.perf_counter()
        status = 500  # if the app crashes before answering, the server error page says 500

        async def send_with_id(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", []), (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = scope["path"]
            if path.startswith("/api/") and path not in NOT_LOGGED:
                fields = {
                    "method": scope["method"],
                    "path": path,
                    "status": status,
                    "ms": round((time.perf_counter() - start) * 1000),
                }
                log.info("%s %s %s", scope["method"], path, status, extra={"fields": fields})


def create_app(context: ApiContext) -> FastAPI:
    if context.settings.erp_backend != "demo":
        raise RuntimeError("the visitor API serves sandboxes only: set ERP_BACKEND=demo (ADR 34)")
    app = FastAPI(title="OrderDesk demo API")
    app.state.context = context
    app.add_middleware(RequestIds)
    app.include_router(router)
    if context.frontend_dir is not None:
        # Production (one container): the API also hands out the built page (`npm run build` → frontend/dist).
        # Mounted AFTER the /api routes, so they are matched first; anything else is a file from dist,
        # and "/" gives index.html (html=True). On a PC this stays off and Vite serves the page.
        app.mount("/", StaticFiles(directory=context.frontend_dir, html=True), name="frontend")
    app.add_exception_handler(AllProvidersFailed, _llm_busy)
    app.add_exception_handler(DailyLimitReached, _llm_limit)  # the more specific handler wins
    return app
