"""Recording LLM calls (observability B2): a row in llm_calls and an event in the live view, per call."""

import logging
from collections.abc import Callable, Sequence

from orderdesk.db import llm_calls
from orderdesk.db.connection import connect
from orderdesk.llm.client import LlmCall, LlmCallListener
from orderdesk.observability.ids import current_ids

log = logging.getLogger(__name__)


def make_llm_call_recorder(database_url: str) -> LlmCallListener:
    """Stores each call with the tenant and email of the current scope. A short connection per call, safe from any
    thread; a failure is logged and never breaks the LLM call."""

    def record(call: LlmCall) -> None:
        ids = current_ids()
        try:
            with connect(database_url) as conn:
                llm_calls.insert(conn, call, ids.get("tenant_id"), ids.get("email_id"))
        except Exception as error:  # noqa: BLE001
            log.warning("could not record an LLM call (%s)", type(error).__name__)

    return record


def all_of(listeners: Sequence[LlmCallListener | None]) -> LlmCallListener:
    active: list[Callable[[LlmCall], None]] = [listener for listener in listeners if listener is not None]

    def notify(call: LlmCall) -> None:
        for listener in active:
            try:
                listener(call)
            except Exception as error:  # noqa: BLE001
                log.warning("LLM call listener failed (%s)", type(error).__name__)

    return notify
