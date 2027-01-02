"""
Rules:
- temporary error (rate limit, timeout, provider down) -> wait a little, retry, then next provider
- invalid answer (no tool call, wrong fields)          -> retry once, then next provider
- permanent error (wrong key, unknown model)           -> next provider at once (retrying would fail again)
"""

import hashlib
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)

ErrorKind = Literal["temporary", "invalid", "permanent"]

ATTEMPTS_PER_PROVIDER = 2
WAIT_SECONDS = (1.0, 3.0)  # wait before the 2nd and 3rd attempt on the same provider


class ChatLike(Protocol):
    """Anything with invoke(messages): a real model, a FallbackLLM, or a FakeLLM in tests."""

    def invoke(self, messages: Sequence[BaseMessage], /) -> Any: ...


class ToolBindable(ChatLike, Protocol):
    """A ChatLike that can be given tools, like a LangChain chat model: llm.bind_tools(tools).invoke(...)."""

    def bind_tools(self, tools: Sequence[Any], /) -> ChatLike: ...


class InvalidAnswer(Exception):
    """The model answered, but not with the expected structure."""


class AllProvidersFailed(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("every LLM provider failed: " + " | ".join(errors))
        self.errors = errors


class DailyLimitReached(AllProvidersFailed):
    """The demo's global daily LLM budget is spent. An AllProvidersFailed, so every caller already degrades
    gracefully: the API answers "busy", the reply falls back to its template, the agent hands the line to a human."""

    def __init__(self) -> None:
        super().__init__(["the daily LLM limit is reached"])


LlmBudget = Callable[[], bool]  # True: this call may go ahead (and is counted)
PROMPT_SHA_CHARS = 12


# sorting errors


def _status_code(error: Exception) -> int | None:
    """Find an HTTP status code on the exceptions raised by the provider SDKs"""
    for candidate in (error, getattr(error, "response", None)):
        for attribute in ("status_code", "code", "status"):
            value = getattr(candidate, attribute, None)
            if isinstance(value, int):
                return value
    return None


def classify_error(error: Exception) -> ErrorKind:
    """Decide what to do with an error: retry (temporary/invalid) or move on (permanent)."""
    if isinstance(error, InvalidAnswer | ValidationError):
        return "invalid"
    if isinstance(error, TimeoutError | ConnectionError):
        return "temporary"
    status = _status_code(error)
    if status is not None:
        if status in (408, 409, 429) or status >= 500:
            return "temporary"  # timeout, rate limit, provider down
        if 400 <= status < 500:
            return "permanent"  # bad key (401/403), unknown model (404), bad request (400)
    name = type(error).__name__.lower()
    if "ratelimit" in name or "timeout" in name or "connection" in name:
        return "temporary"
    return "temporary"  # unknown error


# fallback


@dataclass(frozen=True)
class Provider:
    name: str
    llm: ChatLike


@dataclass
class CallRecord:
    """What happened during the last call: for the audit log and monitoring."""

    provider: str | None = None
    attempts: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LlmCall:
    """One logical LLM call, for monitoring: names and numbers only, never prompts, answers or error text."""

    task: str
    provider: str | None
    model: str | None
    ok: bool
    attempts: int
    fallback: bool
    ms: int
    tokens_in: int | None = None
    tokens_out: int | None = None
    prompt_sha: str | None = None


LlmCallListener = Callable[[LlmCall], None]


def prompt_sha(messages: Sequence[BaseMessage]) -> str | None:
    """Short hash of the system prompt: identifies the prompt version without storing it."""
    for message in messages:
        if isinstance(message, SystemMessage):
            return hashlib.sha256(str(message.content).encode()).hexdigest()[:PROMPT_SHA_CHARS]
    return None


def _unwrap(answer: Any) -> tuple[Any, AIMessage | None]:
    """The parsed answer and the provider's raw message (which carries token usage), for both kinds of model."""
    if isinstance(answer, dict) and "parsed" in answer and "raw" in answer:
        error = answer.get("parsing_error")
        if error is not None:
            raise InvalidAnswer(f"the structured answer could not be parsed ({type(error).__name__})")
        raw = answer["raw"]
        return answer["parsed"], raw if isinstance(raw, AIMessage) else None
    return answer, answer if isinstance(answer, AIMessage) else None


def _tokens(raw: AIMessage | None) -> tuple[int | None, int | None]:
    usage = getattr(raw, "usage_metadata", None) or {}
    return usage.get("input_tokens"), usage.get("output_tokens")


def _split_name(name: str | None) -> tuple[str | None, str | None]:
    if name is None:
        return None, None
    provider, _, model = name.partition(":")
    return provider, model or None


class FallbackLLM:
    """A ChatLike that tries each provider in order. Nodes use it exactly like one model."""

    def __init__(
        self,
        providers: Sequence[Provider],
        schema: type[BaseModel],
        sleep: Callable[[float], None] = time.sleep,
        budget: LlmBudget | None = None,
        *,
        task: str = "llm",
        on_call: LlmCallListener | None = None,
    ) -> None:
        if not providers:
            raise ValueError("FallbackLLM needs at least one provider")
        self.providers = list(providers)
        self.schema = schema
        self.sleep = sleep  # replaced by a no-op in tests, so they do not wait
        self.budget = budget  # None: no cap (tests, Studio, evals)
        self.task = task
        self.on_call = on_call
        self.last_call = CallRecord()

    def invoke(self, messages: Sequence[BaseMessage], /) -> Any:
        if self.budget is not None and not self.budget():
            self.last_call = CallRecord(errors=["daily LLM limit reached"])
            raise DailyLimitReached()
        record = CallRecord()
        start = time.perf_counter()
        for provider in self.providers:
            for attempt in range(1, ATTEMPTS_PER_PROVIDER + 1):
                record.attempts += 1
                try:
                    answer, raw = _unwrap(provider.llm.invoke(messages))
                    if not isinstance(answer, self.schema):
                        raise InvalidAnswer(f"expected {self.schema.__name__}, got {type(answer).__name__}")
                except Exception as error:
                    kind = classify_error(error)
                    record.errors.append(f"{provider.name} #{attempt} {kind}: {type(error).__name__}: {error}"[:300])
                    log.warning("LLM call failed: %s", record.errors[-1])
                    if kind == "permanent":
                        log.error("check the configuration of %s", provider.name)
                        break  # this provider will not work: next one
                    if attempt < ATTEMPTS_PER_PROVIDER and kind == "temporary":
                        self.sleep(WAIT_SECONDS[attempt - 1])  # give the provider a moment
                    continue
                record.provider = provider.name
                record.seconds = round(time.perf_counter() - start, 2)
                self.last_call = record
                self._report(record, start, messages, ok=True, tokens=_tokens(raw))
                return answer
        record.seconds = round(time.perf_counter() - start, 2)
        self.last_call = record
        self._report(record, start, messages, ok=False, tokens=(None, None))
        raise AllProvidersFailed(record.errors)

    def _report(
        self,
        record: CallRecord,
        start: float,
        messages: Sequence[BaseMessage],
        *,
        ok: bool,
        tokens: tuple[int | None, int | None],
    ) -> None:
        if self.on_call is None:
            return
        provider, model = _split_name(record.provider)
        call = LlmCall(
            task=self.task,
            provider=provider,
            model=model,
            ok=ok,
            attempts=record.attempts,
            fallback=ok and record.provider != self.providers[0].name,
            ms=round((time.perf_counter() - start) * 1000),
            tokens_in=tokens[0],
            tokens_out=tokens[1],
            prompt_sha=prompt_sha(messages),
        )
        try:
            self.on_call(call)
        except Exception as error:  # noqa: BLE001
            log.warning("LLM call listener failed (%s)", type(error).__name__)

    def bind_tools(self, tools: Sequence[Any], /) -> "FallbackLLM":
        """The same providers with these tools bound. A new FallbackLLM: the original stays without tools."""
        providers = [Provider(p.name, p.llm.bind_tools(list(tools))) for p in self.providers]
        return FallbackLLM(providers, AIMessage, self.sleep, self.budget, task=self.task, on_call=self.on_call)


#  real providers


def make_chat(provider: str, model: str) -> Any:
    """One provider's chat model. max_retries=0: FallbackLLM decides about retries."""
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        chat = ChatGoogleGenerativeAI(model=model, temperature=0, timeout=60, max_retries=0)
    elif provider == "mistral":
        from langchain_mistralai import ChatMistralAI

        chat = ChatMistralAI(model=model, temperature=0, timeout=60, max_retries=0)
    elif provider == "groq":
        from langchain_groq import ChatGroq

        chat = ChatGroq(model=model, temperature=0, timeout=60, max_retries=0)
    elif provider == "nvidia":
        import os

        from langchain_openai import ChatOpenAI

        chat = ChatOpenAI(
            model=model,
            base_url="https://integrate.api.nvidia.com/v1",
            api_key=os.environ["NVIDIA_API_KEY"],
            temperature=0,
            timeout=60,
            max_retries=0,
        )
    elif provider == "apinex":
        import os

        from langchain_openai import ChatOpenAI

        chat = ChatOpenAI(
            model=model,
            base_url="https://api.apinex.bond/v1",
            api_key=os.environ["APINEX_API_KEY"],
            temperature=0,
            timeout=60,
            max_retries=0,
        )
    else:
        raise ValueError(f"unknown provider {provider!r}")
    return chat


def make_structured_llm(provider: str, model: str, schema: type[BaseModel]) -> ChatLike:
    """One provider, answering with `schema`. include_raw keeps the provider's message, which carries token usage:
    FallbackLLM unwraps it."""
    return make_chat(provider, model).with_structured_output(schema, method="function_calling", include_raw=True)


def make_fallback_llm(
    chain: Sequence[tuple[str, str]],
    schema: type[BaseModel],
    budget: LlmBudget | None = None,
    *,
    task: str = "llm",
    on_call: LlmCallListener | None = None,
) -> FallbackLLM:
    """chain: [("mistral", "mistral-small-latest"), ("groq", "llama-3.3-70b-versatile")]"""
    providers = [Provider(f"{p}:{m}", make_structured_llm(p, m, schema)) for p, m in chain]
    return FallbackLLM(providers, schema, budget=budget, task=task, on_call=on_call)


def make_fallback_chat(
    chain: Sequence[tuple[str, str]],
    budget: LlmBudget | None = None,
    *,
    task: str = "agent",
    on_call: LlmCallListener | None = None,
) -> FallbackLLM:
    """Plain chat models, for agents: call .bind_tools(tools) per run (the tools are bound to one customer)."""
    providers = [Provider(f"{p}:{m}", make_chat(p, m)) for p, m in chain]
    return FallbackLLM(providers, AIMessage, budget=budget, task=task, on_call=on_call)
