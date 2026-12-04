from orderdesk.workflow.tenant_graph import GraphCache, TenantGraph


class FakeBackend:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class FakeOpener:
    def __init__(self) -> None:
        self.opened: dict[int, TenantGraph] = {}
        self.calls: list[int] = []

    def __call__(self, conn, tenant_id: int) -> TenantGraph:
        self.calls.append(tenant_id)
        opened = TenantGraph(graph=f"graph-{tenant_id}", backend=FakeBackend())
        self.opened[tenant_id] = opened
        return opened


def test_a_tenant_graph_is_built_once_and_reused() -> None:
    opener = FakeOpener()
    cache = GraphCache(opener, conn=None)
    assert cache(1003) == "graph-1003"
    assert cache(1003) == "graph-1003"
    assert opener.calls == [1003]


def test_each_tenant_gets_its_own_graph() -> None:
    cache = GraphCache(FakeOpener(), conn=None)
    assert cache(1003) == "graph-1003"
    assert cache(1004) == "graph-1004"


def test_the_least_recently_used_graph_is_evicted_and_closed() -> None:
    opener = FakeOpener()
    cache = GraphCache(opener, conn=None, max_size=2)
    cache(1)
    cache(2)
    cache(1)  # 1 is now the most recently used
    cache(3)  # evicts 2
    assert opener.opened[2].backend.closed is True
    assert opener.opened[1].backend.closed is False
    cache(1)
    assert opener.calls == [1, 2, 3]


def test_close_closes_every_backend() -> None:
    opener = FakeOpener()
    cache = GraphCache(opener, conn=None)
    cache(1)
    cache(2)
    cache.close()
    assert all(opened.backend.closed for opened in opener.opened.values())
