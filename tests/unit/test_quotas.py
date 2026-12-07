"""Demo protection without a database or network: the LLM budget hook, IP hashing, the captcha check, settings."""

import io
import json
from datetime import UTC, date, datetime

import pytest

from orderdesk.api import captcha
from orderdesk.config import load_settings
from orderdesk.domain.classification import EmailClassification
from orderdesk.llm.client import AllProvidersFailed, DailyLimitReached, FallbackLLM, Provider
from orderdesk.services.quotas import IpHasher, next_utc_midnight
from tests.fakes import FakeLLM

GOOD = EmailClassification(evidence="Ci-joint notre BC", label="new_order", confidence="high")


class NeverCalled:
    def invoke(self, messages):
        raise AssertionError("no provider may be called once the daily limit is reached")

    def bind_tools(self, tools):
        return self


def test_a_spent_budget_stops_the_call_before_any_provider() -> None:
    llm = FallbackLLM([Provider("p", NeverCalled())], EmailClassification, budget=lambda: False)

    with pytest.raises(DailyLimitReached) as raised:
        llm.invoke(["hello"])

    assert isinstance(raised.value, AllProvidersFailed)  # every caller already handles it ("busy", fallbacks)
    assert llm.last_call.attempts == 0


def test_each_call_takes_one_unit_of_budget() -> None:
    taken: list[int] = []
    llm = FallbackLLM([Provider("p", FakeLLM(GOOD, GOOD))], EmailClassification, budget=lambda: taken.append(1) is None)

    llm.invoke(["one"])
    llm.invoke(["two"])

    assert len(taken) == 2


def test_the_agent_keeps_the_budget_after_binding_tools() -> None:
    llm = FallbackLLM([Provider("p", NeverCalled())], EmailClassification, budget=lambda: False)

    with pytest.raises(DailyLimitReached):
        llm.bind_tools([]).invoke(["hello"])


def test_ip_hashes_are_keyed_and_change_every_day() -> None:
    hasher = IpHasher("secret")
    monday, tuesday = date(2026, 12, 7), date(2026, 12, 8)

    first = hasher("203.0.113.9", monday)

    assert first == hasher("203.0.113.9", monday)
    assert first != hasher("203.0.113.9", tuesday)
    assert first != IpHasher("other secret")("203.0.113.9", monday)
    assert "203.0.113.9" not in first


def test_postponed_jobs_wait_until_the_next_utc_day() -> None:
    assert next_utc_midnight(datetime(2026, 12, 7, 23, 59, tzinfo=UTC)) == datetime(2026, 12, 8, tzinfo=UTC)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _cloudflare_answers(monkeypatch, answer: dict | Exception) -> list:
    sent: list = []

    def urlopen(request, timeout):
        sent.append(request)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(json.dumps(answer).encode())

    monkeypatch.setattr(captcha.urllib.request, "urlopen", urlopen)
    return sent


def test_a_valid_captcha_passes(monkeypatch) -> None:
    sent = _cloudflare_answers(monkeypatch, {"success": True})

    assert captcha.make_turnstile_check("s3cret")("token-123", "203.0.113.9") is True
    assert b"response=token-123" in sent[0].data and b"remoteip=203.0.113.9" in sent[0].data


@pytest.mark.parametrize("answer", [{"success": False}, {}, OSError("network down"), ValueError("not json")])
def test_a_refused_or_unchecked_captcha_fails_closed(monkeypatch, answer) -> None:
    _cloudflare_answers(monkeypatch, answer)

    assert captcha.make_turnstile_check("s3cret")("token-123", None) is False


@pytest.mark.parametrize("token", [None, "", "x" * (captcha.MAX_TOKEN_CHARS + 1)])
def test_a_missing_or_huge_token_is_refused_without_asking_cloudflare(monkeypatch, token) -> None:
    sent = _cloudflare_answers(monkeypatch, {"success": True})

    assert captcha.make_turnstile_check("s3cret")(token, None) is False
    assert sent == []


def test_without_a_secret_the_captcha_is_off() -> None:
    assert captcha.make_captcha_check(None) is captcha.captcha_off


def test_quota_settings_come_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example/db")
    monkeypatch.setenv("LLM_CALLS_PER_DAY", "50")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "")

    settings = load_settings()

    assert settings.llm_calls_per_day == 50
    assert settings.turnstile_secret is None


def test_a_quota_that_is_not_a_number_is_refused(monkeypatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example/db")
    monkeypatch.setenv("EMAILS_PER_SANDBOX_PER_DAY", "lots")

    with pytest.raises(RuntimeError, match="EMAILS_PER_SANDBOX_PER_DAY"):
        load_settings()
