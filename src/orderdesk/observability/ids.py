"""Step 0 of observability: which tenant, email, job or request the code is working on right now.

Set once where the work starts (the worker, per job; the API, per request), then read by anything that reports:
error reports today, JSON logs next. A sticky note on the current piece of work, so nobody passes email_id by hand.

Only IDs are allowed here, never names, addresses or email text: everything in this note may leave the process.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

IdValue = int | str
ALLOWED_KEYS = frozenset({"tenant_id", "email_id", "job_id", "trace_id", "request_id"})

_scope: ContextVar[dict[str, IdValue] | None] = ContextVar("orderdesk_ids", default=None)


def _checked(ids: dict[str, IdValue | None]) -> dict[str, IdValue]:
    unknown = set(ids) - ALLOWED_KEYS
    if unknown:
        raise ValueError(f"not an allowed ID: {sorted(unknown)} (IDs only: no names, addresses or text)")
    return {key: value for key, value in ids.items() if value is not None}


@contextmanager
def bind_ids(**ids: IdValue | None) -> Iterator[None]:
    """Open a scope (e.g. one job) with these IDs on top of the current ones; closed again on exit."""
    token = _scope.set({**(_scope.get() or {}), **_checked(ids)})
    try:
        yield
    finally:
        _scope.reset(token)


def open_request_scope() -> str:
    """Open the scope of one API request and return its new request id. Not closed on purpose: each request runs in
    its own asyncio task, whose context dies with it, and the error reporter, which sits outside our middleware,
    must still see these IDs when a request crashes."""
    request_id = uuid4().hex[:12]
    _scope.set({"request_id": request_id})
    return request_id


def add_ids(**ids: IdValue | None) -> None:
    """Add IDs to the scope already open, in place (e.g. the tenant, once the cookie is read).

    In place matters: FastAPI runs `def` dependencies and endpoints in worker threads, each with a COPY of the
    context. A copy still points to the same dict, so an ID added by the dependency is seen by the endpoint, the
    error reporter and the logs; setting a new dict would stay in the thread that set it.
    """
    scope = _scope.get()
    if scope is not None:  # no scope open (a test, a CLI command): there is nothing to add to
        scope.update(_checked(ids))


def current_ids() -> dict[str, IdValue]:
    """A copy of the IDs of the work in progress; empty outside any scope."""
    return dict(_scope.get() or {})
