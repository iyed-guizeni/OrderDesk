"""Entry point for LangGraph Studio"""

from langgraph.graph.state import CompiledStateGraph

from orderdesk.config import load_settings
from orderdesk.profiles.packs import get_pack, make_pack_catalogue
from orderdesk.storage import LocalStorage
from orderdesk.workflow.app import build_app_graph

settings = load_settings()
pack = get_pack(settings.business_pack)
GRAPH = build_app_graph(
    LocalStorage(settings.storage_dir),
    make_pack_catalogue(pack),
    checkpointer=None,
    profile=pack.profile,
)


def make_graph() -> CompiledStateGraph:
    return GRAPH
