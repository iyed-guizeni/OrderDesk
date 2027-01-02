"""Build the workflow graph for one tenant: its ERP data, its product synonyms and its business pack.

A graph is bound to one tenant because its adapters are (PostgresDemoErp, PostgresDrafts, PostgresSynonyms).
The worker keeps a small cache of graphs (one thread, one shared connection); the API opens one per request.
"""

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from orderdesk.catalogue.backends import ErpBackend, open_erp_backend
from orderdesk.config import Settings
from orderdesk.db import tenants
from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.observability.llm_calls import all_of, make_llm_call_recorder
from orderdesk.profiles.packs import get_pack
from orderdesk.services.quotas import make_llm_budget
from orderdesk.storage import Storage
from orderdesk.workflow.app import build_app_graph, make_app_llms
from orderdesk.workflow.events import report_llm_call

GRAPH_CACHE_SIZE = 32


@dataclass(frozen=True)
class TenantGraph:
    graph: CompiledStateGraph
    backend: ErpBackend

    def close(self) -> None:
        self.backend.close()


GraphOpener = Callable[[psycopg.Connection, int], TenantGraph]


def tenant_pack_name(conn: psycopg.Connection, tenant_id: int, default_pack: str) -> str:
    """A sandbox uses the pack it was created with; dev tenants (no tenants row) use BUSINESS_PACK."""
    tenant = tenants.get(conn, tenant_id)
    return tenant.pack if tenant is not None else default_pack


def make_graph_opener(settings: Settings, storage: Storage, checkpointer: BaseCheckpointSaver) -> GraphOpener:
    """Every graph it opens counts its LLM calls against the global daily cap (settings.llm_calls_per_day).
    The model clients are built once here and shared by every tenant's graph."""
    llms = make_app_llms(
        make_llm_budget(settings.database_url, settings.llm_calls_per_day),
        on_call=all_of([make_llm_call_recorder(settings.database_url), report_llm_call]),
    )

    def open_graph(conn: psycopg.Connection, tenant_id: int) -> TenantGraph:
        backend = open_erp_backend(settings, conn, tenant_id)
        try:
            pack = get_pack(tenant_pack_name(conn, tenant_id, settings.business_pack))
            graph = build_app_graph(
                storage,
                backend.catalogue,
                checkpointer,
                backend.writer,
                PostgresSynonyms(conn, tenant_id),
                profile=pack.profile,
                llms=llms,
            )
        except Exception:
            backend.close()
            raise
        return TenantGraph(graph, backend)

    return open_graph


class GraphCache:
    """The most recently used tenants' graphs, for the worker (one thread, one shared connection)."""

    def __init__(self, opener: GraphOpener, conn: psycopg.Connection, max_size: int = GRAPH_CACHE_SIZE) -> None:
        self.opener = opener
        self.conn = conn
        self.max_size = max_size
        self._graphs: OrderedDict[int, TenantGraph] = OrderedDict()

    def __call__(self, tenant_id: int) -> CompiledStateGraph:
        cached = self._graphs.get(tenant_id)
        if cached is not None:
            self._graphs.move_to_end(tenant_id)
            return cached.graph
        opened = self.opener(self.conn, tenant_id)
        self._graphs[tenant_id] = opened
        if len(self._graphs) > self.max_size:
            _oldest, evicted = self._graphs.popitem(last=False)
            evicted.close()
        return opened.graph

    def close(self) -> None:
        for opened in self._graphs.values():
            opened.close()
        self._graphs.clear()
