"""Quotas for the public demo (ADR 36): no accounts, so abuse is limited by daily counters and a global LLM cap.

The main risk is someone draining our free LLM quotas: the global cap is checked on every LLM call (FallbackLLM),
and new emails are refused once it is spent. Counters are per UTC day.
"""

import hashlib
import hmac
import logging
import secrets
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta

from orderdesk.db import usage
from orderdesk.db.connection import connect
from orderdesk.llm.client import LlmBudget

log = logging.getLogger(__name__)

GLOBAL_KEY = "global"
Clock = Callable[[], datetime]


def utc_day(now: datetime) -> date:
    return now.astimezone(UTC).date()


def next_utc_midnight(now: datetime) -> datetime:
    return datetime.combine(utc_day(now) + timedelta(days=1), time(0), tzinfo=UTC)


def make_llm_budget(database_url: str, calls_per_day: int, clock: Clock = lambda: datetime.now(UTC)) -> LlmBudget:
    """Counts each LLM call in Postgres, shared by every API and worker process. A short connection per call:
    an LLM call takes seconds, so a few milliseconds here do not matter, and it is safe from any thread."""

    def take() -> bool:
        with connect(database_url) as conn:
            allowed = usage.take(conn, "llm_calls", GLOBAL_KEY, calls_per_day, utc_day(clock()))
        if not allowed:
            log.warning("the daily LLM limit (%s calls) is reached", calls_per_day)
        return allowed

    return take


def llm_budget_left(conn, calls_per_day: int, now: datetime) -> bool:
    return usage.used(conn, "llm_calls", GLOBAL_KEY, utc_day(now)) < calls_per_day


class IpHasher:
    """IP addresses are never stored: only a keyed hash that also changes every day (it cannot be linked across
    days, and without the secret it cannot be reversed by trying all IPv4 addresses)."""

    def __init__(self, secret: str | None) -> None:
        if secret is None:
            log.warning("IP_HASH_SECRET is not set: using a random one, per-IP counts reset on restart")
            secret = secrets.token_hex(32)
        self._key = secret.encode()

    def __call__(self, ip: str, day: date) -> str:
        return hmac.new(self._key, f"{day.isoformat()}|{ip}".encode(), hashlib.sha256).hexdigest()
