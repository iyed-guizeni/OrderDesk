from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from orderdesk.api.app import RequestIds
from orderdesk.observability.ids import add_ids, bind_ids, current_ids


def test_outside_any_scope_there_are_no_ids_and_adding_does_nothing() -> None:
    add_ids(tenant_id=1)
    assert current_ids() == {}


def test_a_scope_holds_its_ids_until_it_closes() -> None:
    with bind_ids(tenant_id=3, email_id=41, job_id=7):
        assert current_ids() == {"tenant_id": 3, "email_id": 41, "job_id": 7}
    assert current_ids() == {}


def test_a_nested_scope_adds_to_the_outer_one_without_changing_it() -> None:
    with bind_ids(tenant_id=3):
        with bind_ids(email_id=41):
            add_ids(trace_id="abc")
            assert current_ids() == {"tenant_id": 3, "email_id": 41, "trace_id": "abc"}
        assert current_ids() == {"tenant_id": 3}


def test_none_values_are_left_out() -> None:
    with bind_ids(tenant_id=3, email_id=None):
        assert current_ids() == {"tenant_id": 3}


def test_only_ids_are_accepted_never_names_or_text() -> None:
    with pytest.raises(ValueError, match="not an allowed ID"):
        with bind_ids(sender="a@b.example"):
            pass
    with bind_ids(tenant_id=3), pytest.raises(ValueError, match="not an allowed ID"):
        add_ids(subject="Commande")


def test_an_id_added_in_another_thread_reaches_the_scope() -> None:
    # What FastAPI does: a `def` dependency runs in a worker thread with a COPY of the request's context.
    with bind_ids(request_id="r1"):
        with ThreadPoolExecutor(1) as pool:
            pool.submit(copy_context().run, add_ids, tenant_id=9).result()
        assert current_ids() == {"request_id": "r1", "tenant_id": 9}


def test_each_request_gets_its_ids_and_the_dependency_tenant_reaches_the_endpoint() -> None:
    app = FastAPI()
    app.add_middleware(RequestIds)

    def tenant() -> int:  # like current_sandbox: a `def` dependency, so another thread
        add_ids(tenant_id=5)
        return 5

    @app.get("/ids")
    def ids(_tenant: int = Depends(tenant)) -> dict:
        return current_ids()

    client = TestClient(app)
    first, second = client.get("/ids"), client.get("/ids")
    assert first.json()["tenant_id"] == 5
    assert first.json()["request_id"] == first.headers["x-request-id"]
    assert first.headers["x-request-id"] != second.headers["x-request-id"]  # a new scope per request
