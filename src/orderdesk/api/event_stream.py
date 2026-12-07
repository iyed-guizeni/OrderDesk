"""Server-Sent Events: push a sandbox's workflow events to the browser.

The browser opens `new EventSource("/api/events")`; the cookie goes with it (same site), so no token in the URL.
1. Replay: everything after the last seq the browser has (0 at first, or the Last-Event-ID header it sends by
   itself when it reconnects), so a refresh or a dropped connection misses nothing.
2. Then poll the table about twice a second for new events. Simple, and enough for a demo.
The stream ends after SSE_MAX_SECONDS; EventSource reconnects on its own and continues from its Last-Event-ID.
"""

import json
import time
from collections.abc import Callable, Iterator

from orderdesk.db import events
from orderdesk.db.connection import connect
from orderdesk.db.events import EVENTS_PAGE, Event
from orderdesk.db.tenant_scope import scope_to_tenant

SSE_POLL_SECONDS = 0.5
SSE_KEEPALIVE_SECONDS = 15  # a comment line, so proxies do not close a quiet connection
SSE_MAX_SECONDS = 600
SSE_RETRY_MS = 2_000  # how long EventSource waits before reconnecting


def sse_message(event: Event) -> str:
    data = {
        "seq": event.seq,
        "email_id": event.email_id,
        "type": event.type,
        "node": event.node,
        "facts": event.facts,
        "ms": event.ms,
        "at": event.created_at.isoformat(),
    }
    return f"id: {event.seq}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def last_event_id(header: str | None, after: int) -> int:
    """The browser's Last-Event-ID (sent on reconnect) wins over the ?after= query parameter."""
    if header is not None and header.strip().isdigit():
        return int(header.strip())
    return after


def event_stream(
    database_url: str,
    tenant_id: int,
    after: int,
    max_seconds: float = SSE_MAX_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Iterator[str]:
    yield f"retry: {SSE_RETRY_MS}\n\n"
    conn = connect(database_url)  # its own connection: it lives as long as the stream, not the request
    try:
        scope_to_tenant(conn, tenant_id)  # Row-Level Security: this stream can only ever read its own events
        last = after
        deadline = clock() + max_seconds
        quiet_since = clock()
        while True:
            page = events.list_after(conn, tenant_id, last)
            for event in page:
                yield sse_message(event)
                last = event.seq
            if len(page) == EVENTS_PAGE:
                continue  # more are waiting: send them before sleeping
            now = clock()
            if page:
                quiet_since = now
            if now >= deadline:
                return
            if now - quiet_since >= SSE_KEEPALIVE_SECONDS:
                yield ": keepalive\n\n"
                quiet_since = now
            sleep(SSE_POLL_SECONDS)
    finally:
        conn.close()
