"""Build the production workflow graph without creating resources at import time."""

from dataclasses import dataclass

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.catalogue.ports import Catalogue, ErpWriter, SynonymStore
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.extraction import ExtractedOrder
from orderdesk.domain.handoff import HandoffNote
from orderdesk.domain.orders import OrderChanges
from orderdesk.domain.reply import ReplyText
from orderdesk.domain.resolution import CandidateChoice
from orderdesk.llm.client import (
    ChatLike,
    LlmBudget,
    LlmCallListener,
    ToolBindable,
    make_fallback_chat,
    make_fallback_llm,
)
from orderdesk.storage import Storage
from orderdesk.workflow.graph import build_graph

PROVIDER_CHAIN = [
    ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    ("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b"),
    ("nvidia", "mistralai/mistral-large-4-1t-a52b"),
    ("gemini", "gemini-3.5-flash-lite"),
]


@dataclass(frozen=True)
class AppLlms:
    """The model clients. They do not depend on the tenant: build them once per process and share them
    (building them takes seconds, far too slow for every API request)."""

    classify: ChatLike
    extract: ChatLike
    choose: ChatLike
    agent: ToolBindable
    reply: ChatLike
    handoff: ChatLike
    changes: ChatLike


def make_app_llms(llm_budget: LlmBudget | None = None, on_call: LlmCallListener | None = None) -> AppLlms:
    def structured(schema: type, task: str) -> ChatLike:
        return make_fallback_llm(PROVIDER_CHAIN, schema, llm_budget, task=task, on_call=on_call)

    return AppLlms(
        classify=structured(EmailClassification, "classify"),
        extract=structured(ExtractedOrder, "extract"),
        choose=structured(CandidateChoice, "choose"),
        agent=make_fallback_chat(PROVIDER_CHAIN, llm_budget, task="agent", on_call=on_call),
        reply=structured(ReplyText, "reply"),
        handoff=structured(HandoffNote, "handoff"),
        changes=structured(OrderChanges, "changes"),
    )


def build_app_graph(
    storage: Storage,
    catalogue: Catalogue,
    checkpointer: BaseCheckpointSaver | None,
    writer: ErpWriter | None = None,
    synonyms: SynonymStore | None = None,
    *,
    profile: str,
    llm_budget: LlmBudget | None = None,
    llms: AppLlms | None = None,
) -> CompiledStateGraph:
    """Construct the application graph and its model clients on demand."""
    if (writer is None or synonyms is None) and not isinstance(catalogue, MemoryCatalogue):
        raise TypeError("writer and synonyms are required unless the catalogue is a MemoryCatalogue")
    if llms is None:
        llms = make_app_llms(llm_budget)
    return build_graph(
        classify_llm=llms.classify,
        extract_llm=llms.extract,
        choose_llm=llms.choose,
        agent_llm=llms.agent,
        profile=profile,
        storage=storage,
        erp=catalogue,
        search=catalogue,
        aliases=synonyms if synonyms is not None else catalogue,
        writer=writer if writer is not None else catalogue,
        alias_writer=synonyms if synonyms is not None else catalogue,
        checkpointer=checkpointer,
        reply_llm=llms.reply,
        handoff_llm=llms.handoff,
        changes_llm=llms.changes,
    )
