"""Per-call records of FallbackLLM (observability B2), their live events, and the recorder."""

import logging

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel

from orderdesk.domain.classification import EmailClassification
from orderdesk.llm.client import AllProvidersFailed, FallbackLLM, LlmCall, Provider, prompt_sha
from orderdesk.observability.llm_calls import all_of, make_llm_call_recorder
from orderdesk.workflow.events import LLM_CALL, llm_calls_reported_to, report_llm_call, stream_graph
from tests.fakes import FakeLLM

GOOD = EmailClassification(evidence="Ci-joint notre BC", label="new_order", confidence="high")
MESSAGES = [SystemMessage(content="Classify emails."), HumanMessage(content="Bonjour, 3 mitigeurs")]


def _raw(parsed, tokens_in: int = 812, tokens_out: int = 64, error: Exception | None = None) -> dict:
    usage = {"input_tokens": tokens_in, "output_tokens": tokens_out, "total_tokens": tokens_in + tokens_out}
    return {"raw": AIMessage(content="", usage_metadata=usage), "parsed": parsed, "parsing_error": error}


class HTTPError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _llm(*providers: tuple[str, FakeLLM], calls: list[LlmCall]) -> FallbackLLM:
    return FallbackLLM(
        [Provider(name, fake) for name, fake in providers],
        EmailClassification,
        sleep=lambda _seconds: None,
        task="classify",
        on_call=calls.append,
    )


def test_a_call_is_recorded_with_provider_model_tokens_and_prompt_version() -> None:
    calls: list[LlmCall] = []
    llm = _llm(("nvidia:nvidia/nemotron-3.5", FakeLLM(_raw(GOOD))), calls=calls)

    assert llm.invoke(MESSAGES) == GOOD

    [call] = calls
    assert (call.task, call.provider, call.model) == ("classify", "nvidia", "nvidia/nemotron-3.5")
    assert (call.ok, call.attempts, call.fallback) == (True, 1, False)
    assert (call.tokens_in, call.tokens_out) == (812, 64)
    assert call.prompt_sha == prompt_sha(MESSAGES) and len(call.prompt_sha) == 12
    assert isinstance(call.ms, int)


def test_an_answer_from_a_later_provider_is_a_fallback() -> None:
    calls: list[LlmCall] = []
    llm = _llm(("mistral:small", FakeLLM(HTTPError(401))), ("groq:llama", FakeLLM(_raw(GOOD))), calls=calls)

    llm.invoke(MESSAGES)

    [call] = calls
    assert (call.provider, call.model, call.attempts, call.fallback) == ("groq", "llama", 2, True)


def test_an_unparsable_answer_is_invalid_and_tries_the_next_provider() -> None:
    calls: list[LlmCall] = []
    broken = FakeLLM(_raw(None, error=ValueError("not json")))
    llm = _llm(("mistral:small", broken), ("groq:llama", FakeLLM(_raw(GOOD))), calls=calls)

    assert llm.invoke(MESSAGES) == GOOD
    assert any("invalid" in error for error in llm.last_call.errors)
    assert calls[0].provider == "groq"


def test_a_failed_call_is_recorded_without_provider() -> None:
    calls: list[LlmCall] = []
    llm = _llm(("mistral:small", FakeLLM(HTTPError(401))), calls=calls)

    with pytest.raises(AllProvidersFailed):
        llm.invoke(MESSAGES)

    [call] = calls
    assert (call.ok, call.provider, call.model, call.fallback, call.tokens_in) == (False, None, None, False, None)


def test_a_plain_answer_without_usage_has_no_tokens() -> None:
    calls: list[LlmCall] = []
    _llm(("mistral:small", FakeLLM(GOOD)), calls=calls).invoke([HumanMessage(content="x")])

    assert (calls[0].tokens_in, calls[0].tokens_out, calls[0].prompt_sha) == (None, None, None)


def test_agent_calls_keep_task_and_listener_and_read_tokens_from_the_message() -> None:
    class Bindable(FakeLLM):
        def bind_tools(self, _tools):
            return self

    calls: list[LlmCall] = []
    answer = AIMessage(content="", usage_metadata={"input_tokens": 50, "output_tokens": 7, "total_tokens": 57})
    agent = FallbackLLM([Provider("nvidia:m", Bindable(answer))], AIMessage, task="agent", on_call=calls.append)

    agent.bind_tools([]).invoke(MESSAGES)

    assert (calls[0].task, calls[0].tokens_in, calls[0].tokens_out) == ("agent", 50, 7)


def test_a_failing_listener_never_breaks_the_call(caplog: pytest.LogCaptureFixture) -> None:
    def broken(_call: LlmCall) -> None:
        raise RuntimeError("database down")

    llm = FallbackLLM([Provider("m:x", FakeLLM(_raw(GOOD)))], EmailClassification, on_call=broken)

    assert llm.invoke(MESSAGES) == GOOD
    assert "LLM call listener failed (RuntimeError)" in caplog.text


def test_all_of_tells_every_listener_even_after_one_fails() -> None:
    seen: list[str] = []

    def broken(_call: LlmCall) -> None:
        raise RuntimeError

    call = LlmCall("classify", "m", "x", True, 1, False, 10)
    all_of([broken, None, lambda c: seen.append(c.task)])(call)

    assert seen == ["classify"]


def test_the_recorder_logs_a_database_failure_and_carries_on(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="orderdesk.observability.llm_calls")
    record = make_llm_call_recorder("postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")

    record(LlmCall("classify", "m", "x", True, 1, False, 10))

    assert "could not record an LLM call" in caplog.text


def test_outside_a_graph_run_an_llm_call_event_goes_nowhere() -> None:
    report_llm_call(LlmCall("classify", "m", "x", True, 1, False, 10))


def test_a_routed_llm_call_event_names_its_node() -> None:
    sent: list[dict] = []
    with llm_calls_reported_to(sent.append, "resolve_agent"):
        report_llm_call(LlmCall("agent", "nvidia", "m", True, 1, False, 900, 50, 7, "abc"))

    assert sent[0]["type"] == LLM_CALL and sent[0]["node"] == "resolve_agent" and sent[0]["tokens_in"] == 50


class _State(BaseModel):
    done: bool = False


def test_a_call_inside_a_node_becomes_a_whitelisted_event() -> None:
    llm = FallbackLLM([Provider("nvidia:m", FakeLLM(_raw(GOOD)))], EmailClassification, on_call=report_llm_call)

    def classification(_state: _State) -> dict:
        llm.invoke(MESSAGES)
        return {"done": True}

    builder = StateGraph(_State)
    builder.add_node("classification", classification)
    builder.add_edge(START, "classification")
    builder.add_edge("classification", END)
    events: list[tuple] = []

    stream_graph(
        builder.compile(), {}, {}, lambda kind, node=None, facts=None, ms=None: events.append((kind, node, facts))
    )

    [(kind, node, facts)] = [event for event in events if event[0] == LLM_CALL]
    assert node == "classification"
    assert facts == {
        "task": "llm",
        "provider": "nvidia",
        "model": "m",
        "ok": True,
        "attempts": 1,
        "fallback": False,
        "ms": facts["ms"],
        "tokens_in": 812,
        "tokens_out": 64,
    }
    assert "prompt_sha" not in facts
