"""Build the production workflow graph without creating resources at import time."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.catalogue.ports import Catalogue, ErpWriter, SynonymStore
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.extraction import ExtractedOrder
from orderdesk.domain.reply import ReplyText
from orderdesk.domain.resolution import CandidateChoice
from orderdesk.llm.client import LlmBudget, make_fallback_chat, make_fallback_llm
from orderdesk.storage import Storage
from orderdesk.workflow.graph import build_graph

PROVIDER_CHAIN = [
    ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    ("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b"),
    ("nvidia", "mistralai/mistral-large-4-1t-a52b"),
    ("gemini", "gemini-3.5-flash-lite"),
]


def build_app_graph(
    storage: Storage,
    catalogue: Catalogue,
    checkpointer: BaseCheckpointSaver | None,
    writer: ErpWriter | None = None,
    synonyms: SynonymStore | None = None,
    *,
    profile: str,
    llm_budget: LlmBudget | None = None,
) -> CompiledStateGraph:
    """Construct the application graph and its model clients on demand."""
    if (writer is None or synonyms is None) and not isinstance(catalogue, MemoryCatalogue):
        raise TypeError("writer and synonyms are required unless the catalogue is a MemoryCatalogue")
    return build_graph(
        classify_llm=make_fallback_llm(PROVIDER_CHAIN, EmailClassification, llm_budget),
        extract_llm=make_fallback_llm(PROVIDER_CHAIN, ExtractedOrder, llm_budget),
        choose_llm=make_fallback_llm(PROVIDER_CHAIN, CandidateChoice, llm_budget),
        agent_llm=make_fallback_chat(PROVIDER_CHAIN, llm_budget),
        profile=profile,
        storage=storage,
        erp=catalogue,
        search=catalogue,
        aliases=synonyms if synonyms is not None else catalogue,
        writer=writer if writer is not None else catalogue,
        alias_writer=synonyms if synonyms is not None else catalogue,
        checkpointer=checkpointer,
        reply_llm=make_fallback_llm(PROVIDER_CHAIN, ReplyText, llm_budget),
    )
