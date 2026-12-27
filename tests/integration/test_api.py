"""The visitor API against real Postgres, with fake LLMs (no network)."""

import json
import secrets
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from orderdesk.api.app import ApiContext, create_app
from orderdesk.api.session import COOKIE_NAME, hash_token
from orderdesk.catalogue.backends import ErpBackend
from orderdesk.config import load_settings
from orderdesk.db import tenants, usage
from orderdesk.db.checkpointer import open_checkpointer
from orderdesk.db.connection import connect
from orderdesk.db.demo_erp import PostgresDemoErp
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.jobs.queue import PROCESS_EMAIL
from orderdesk.jobs.worker import HANDLERS, make_tenant_process_email, run_until_empty
from orderdesk.profiles.packs import get_pack
from orderdesk.services.quotas import IpHasher, utc_day
from orderdesk.services.sandbox import delete_sandbox
from orderdesk.storage import LocalStorage
from orderdesk.workflow.graph import build_graph
from orderdesk.workflow.tenant_graph import GraphCache, TenantGraph
from tests.fakes import FakeLLM

pytestmark = pytest.mark.integration

PROFILE = "Synthetic API-test business."
HTTPS = "https://testserver"  # the cookie is Secure: the test client only sends it back over https
LEA, MARC = {"persona": "lea"}, {"persona": "marc"}  # sales assistant (limit 1,000 €), sales manager


class NoAgent:
    def bind_tools(self, tools):
        raise AssertionError("the agent must not run in this test")


def _extracted() -> ExtractedOrder:
    return ExtractedOrder(
        po_number="DUR-1203",
        lines=[
            ExtractedLine(
                raw_text="3 mitigeurs lavabo Arvea noir mat",
                quantity=3,
                unit="piece",
                product=ProductInfo(kind="named", text="mitigeur lavabo Arvea noir mat", code_as_written="FA21011"),
            )
        ],
    )


def _make_opener(storage, saver):
    def open_graph(conn: psycopg.Connection, tenant_id: int) -> TenantGraph:
        erp = PostgresDemoErp(conn, tenant_id)
        drafts = PostgresDrafts(conn, tenant_id)
        synonyms = PostgresSynonyms(conn, tenant_id)
        graph = build_graph(
            FakeLLM(EmailClassification(evidence="Merci de nous préparer", label="new_order", confidence="high")),
            FakeLLM(_extracted()),
            FakeLLM(None),
            NoAgent(),
            PROFILE,
            storage,
            erp,
            erp,
            synonyms,
            drafts,
            synonyms,
            checkpointer=saver,
        )
        return TenantGraph(graph, ErpBackend("demo", erp, drafts))

    return open_graph


class Api:
    """The app, a controllable clock and the sandboxes created during one test (deleted afterwards)."""

    def __init__(self, conn: psycopg.Connection, database_url: str, storage: LocalStorage) -> None:
        self.conn = conn
        self.database_url = database_url
        self.saver = open_checkpointer(database_url)
        self.now = datetime.now(UTC)
        self.opener = _make_opener(storage, self.saver)
        self.hash_ip = IpHasher(secrets.token_hex(16))  # a fresh secret: this test's per-IP counter is its own
        self.context = ApiContext(
            settings=replace(load_settings(), erp_backend="demo", turnstile_secret=None, turnstile_site_key=None),
            pack=get_pack("rivalia"),
            storage=storage,
            checkpointer=self.saver,
            open_graph=self.opener,
            clock=lambda: self.now,
            sse_max_seconds=0,  # a test stream ends right after the replay
            hash_ip=self.hash_ip,
        )
        self.app = create_app(self.context)
        self.sandbox_ids: list[int] = []

    def change(self, **settings_or_context) -> None:
        """Rebuild the app with other quota settings or another captcha check."""
        settings = {k: v for k, v in settings_or_context.items() if hasattr(self.context.settings, k)}
        others = {k: v for k, v in settings_or_context.items() if k not in settings}
        self.context = replace(self.context, settings=replace(self.context.settings, **settings), **others)
        self.app = create_app(self.context)

    def client(self) -> TestClient:
        return TestClient(self.app, base_url=HTTPS)

    def new_sandbox(self) -> TestClient:
        client = self.client()
        response = client.post("/api/sandboxes")
        assert response.status_code == 201
        self.sandbox_ids.append(response.json()["id"])
        return client

    def run_worker(self, tenant_id: int) -> None:
        worker_conn = connect(self.database_url)
        graphs = GraphCache(self.opener, worker_conn)
        try:
            handlers = {**HANDLERS, PROCESS_EMAIL: make_tenant_process_email(graphs)}
            run_until_empty(self.conn, "api-test-worker", handlers, [tenant_id])
        finally:
            graphs.close()
            worker_conn.close()

    def close(self) -> None:
        self.conn.execute(
            "DELETE FROM usage_counters WHERE (scope = 'emails_per_sandbox' AND key = ANY(%s)) OR key = %s",
            ([str(tenant_id) for tenant_id in self.sandbox_ids], self.hash_ip("testclient", utc_day(self.now))),
        )
        for tenant_id in self.sandbox_ids:
            if tenants.get(self.conn, tenant_id) is not None:
                delete_sandbox(self.conn, self.saver, tenant_id)
        self.saver.conn.close()


@pytest.fixture
def api(conn: psycopg.Connection, database_url: str, storage: LocalStorage) -> Iterator[Api]:
    api = Api(conn, database_url, storage)
    try:
        yield api
    finally:
        api.close()


def test_without_a_cookie_every_sandbox_endpoint_is_401(api: Api) -> None:
    client = api.client()
    assert client.get("/api/sandbox").status_code == 401
    assert client.get("/api/emails").status_code == 401
    assert client.get("/api/reviews").status_code == 401
    assert client.post("/api/mailbox/send", json={"sample": "fr-order"}).status_code == 401
    assert client.post("/api/reviews/1/approve", json=LEA).status_code == 401
    assert client.get("/api/erp/quotations").status_code == 401


def test_create_sets_a_secure_httponly_cookie_and_stores_only_its_hash(api: Api) -> None:
    client = api.client()
    response = client.post("/api/sandboxes")
    assert response.status_code == 201
    api.sandbox_ids.append(response.json()["id"])

    header = response.headers["set-cookie"].lower()
    assert "httponly" in header and "secure" in header and "samesite=lax" in header
    assert "max-age=86400" in header

    token = client.cookies[COOKIE_NAME]
    stored = api.conn.execute("SELECT token_hash FROM tenants WHERE id = %s", (response.json()["id"],)).fetchone()
    assert stored == (hash_token(token),)
    assert token not in stored


def test_a_new_sandbox_expires_after_24_hours_with_the_pack_data(api: Api) -> None:
    client = api.new_sandbox()
    sandbox = client.get("/api/sandbox").json()
    assert sandbox["pack"] == "rivalia"
    assert datetime.fromisoformat(sandbox["expires_at"]) == api.now + timedelta(hours=24)
    assert PostgresDemoErp(api.conn, sandbox["id"]).product_count() == 16
    samples = {sample["key"]: sample["language"] for sample in client.get("/api/samples").json()}
    assert samples["fr-order"] == "fr" and samples["en-codes"] == "en"


def test_the_public_config_needs_no_sandbox(api: Api) -> None:
    response = api.client().get("/api/config")
    assert response.status_code == 200
    assert response.json() == {
        "turnstile_site_key": None,
        "max_subject_chars": 200,
        "max_email_chars": 5000,
        "contact_linkedin_url": None,  # not configured: the page hides the button
        "source_code_url": None,
        "publisher_name": None,
        "hosting_provider": None,
    }


def test_health_is_ok_when_the_database_answers(api: Api) -> None:
    response = api.client().get("/api/health")  # no sandbox needed: the smoke test and keep-alive have none
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_names_the_commit_running_when_it_is_known(api: Api) -> None:
    api.change(version="740d993")  # online: Render's RENDER_GIT_COMMIT; the deploy workflow waits for its commit
    assert api.client().get("/api/health").json() == {"status": "ok", "version": "740d993"}


def test_health_is_503_when_the_database_does_not_answer(api: Api) -> None:
    api.change(database_url="postgresql://nobody@127.0.0.1:1/none")  # port 1: nothing listens there
    response = api.client().get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "database unavailable"}  # no error text leaked


def test_the_built_page_is_served_next_to_the_api(api: Api, tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>OrderDesk</title>", encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('hi')", encoding="utf-8")
    api.change(frontend_dir=tmp_path)
    client = api.client()

    page = client.get("/")
    assert page.status_code == 200 and "<title>OrderDesk</title>" in page.text
    assert client.get("/assets/app.js").text == "console.log('hi')"
    assert client.get("/api/health").json() == {"status": "ok"}  # /api still reaches the API, not the files
    assert client.get("/../pyproject.toml").status_code == 404  # nothing outside the folder


def test_without_a_built_page_only_the_api_answers(api: Api) -> None:
    assert api.client().get("/").status_code == 404  # on a PC, Vite serves the page


def test_creating_again_from_the_same_browser_returns_the_same_sandbox(api: Api) -> None:
    client = api.new_sandbox()
    again = client.post("/api/sandboxes")
    assert again.status_code == 200
    assert again.json()["id"] == api.sandbox_ids[0]


def test_an_unknown_cookie_is_401(api: Api) -> None:
    client = api.client()
    client.cookies.set(COOKIE_NAME, "forged-token", domain="testserver")
    assert client.get("/api/sandbox").status_code == 401


def test_an_expired_sandbox_is_401(api: Api) -> None:
    client = api.new_sandbox()
    api.now += timedelta(hours=24, seconds=1)
    assert client.get("/api/sandbox").status_code == 401


def test_sandboxes_cannot_see_or_act_on_each_other(api: Api) -> None:
    alice, bob = api.new_sandbox(), api.new_sandbox()
    sent = alice.post("/api/mailbox/send", json={"sample": "fr-order"})
    assert sent.status_code == 202
    email_id = sent.json()["email_id"]
    api.run_worker(api.sandbox_ids[0])

    assert len(alice.get("/api/emails").json()) == 1
    assert bob.get("/api/emails").json() == []
    assert bob.get("/api/reviews").json() == []
    assert bob.get(f"/api/reviews/{email_id}").status_code == 404
    assert bob.post(f"/api/reviews/{email_id}/approve", json=MARC).status_code == 409
    assert alice.get(f"/api/reviews/{email_id}").status_code == 200


def test_send_refuses_unknown_samples_and_unknown_senders(api: Api) -> None:
    client = api.new_sandbox()
    assert client.post("/api/mailbox/send", json={"sample": "nope"}).status_code == 404
    stranger = {"sender": "someone@elsewhere.example", "subject": "Hi", "body": "2 FA21010"}
    assert client.post("/api/mailbox/send", json=stranger).status_code == 422
    both = {"sample": "fr-order", "body": "and this"}
    assert client.post("/api/mailbox/send", json=both).status_code == 422


def test_a_free_text_email_from_a_client_is_received(api: Api) -> None:
    client = api.new_sandbox()
    email = {"sender": "orders@bathhouse-supply.example", "subject": "Order", "body": "Please send FA21020 x2."}
    sent = client.post("/api/mailbox/send", json=email)
    assert sent.status_code == 202 and sent.json()["status"] == "new"
    [listed] = client.get("/api/emails").json()
    assert listed["from_name"] == "Bathhouse Supply"
    assert listed["subject"] == "Order"
    assert listed["job_status"] == "pending"


def test_the_whole_demo_path_over_http(api: Api) -> None:
    client = api.new_sandbox()
    email_id = client.post("/api/mailbox/send", json={"sample": "fr-order"}).json()["email_id"]
    api.run_worker(api.sandbox_ids[0])

    [listed] = client.get("/api/emails").json()
    assert (listed["job_status"], listed["workflow_status"]) == ("done", "waiting_review")
    assert [review["email_id"] for review in client.get("/api/reviews").json()] == [email_id]

    review = client.get(f"/api/reviews/{email_id}").json()
    assert review["draft"]["po_number"] == "DUR-1203"
    assert review["draft"]["total"] == 477.0

    approved = client.post(
        f"/api/reviews/{email_id}/approve", json={**LEA, "changes": [{"line_index": 0, "quantity": 4}]}
    )
    assert approved.status_code == 200
    body = approved.json()
    assert body["outcome"] == "approved" and body["reply_waiting"] is True
    assert body["erp_quotation_id"].startswith("DRAFT-")

    [quotation] = client.get("/api/erp/quotations").json()
    assert quotation["id"] == body["erp_quotation_id"]
    assert quotation["customer"] == "Plomberie Durand"
    assert quotation["client_ref"] == "DUR-1203"
    assert quotation["lines"] == [
        {"code": "FA21011", "name": "Mitigeur lavabo Arvea", "finish": "noir mat", "quantity": 4.0, "unit_price": 159.0}
    ]
    assert quotation["total"] == 636.0

    [reply] = client.get("/api/replies").json()
    assert reply["email_id"] == email_id and reply["status"] == "waiting"
    sent = client.post(f"/api/replies/{email_id}/send", json={**LEA, "text": "Bonjour, c'est noté. Rivalia"})
    assert sent.status_code == 200 and sent.json()["outcome"] == "sent"
    assert client.get(f"/api/replies/{email_id}").json()["final_body"] == "Bonjour, c'est noté. Rivalia"

    [listed] = client.get("/api/emails").json()
    assert (listed["workflow_status"], listed["reply_status"]) == ("approved", "sent")
    assert client.post(f"/api/reviews/{email_id}/approve", json=MARC).status_code == 409
    assert client.post(f"/api/replies/{email_id}/send", json=MARC).status_code == 409


def test_reject_without_notifying_ends_with_no_reply(api: Api) -> None:
    client = api.new_sandbox()
    email_id = client.post("/api/mailbox/send", json={"sample": "fr-order"}).json()["email_id"]
    api.run_worker(api.sandbox_ids[0])
    rejected = client.post(f"/api/reviews/{email_id}/reject", json={**MARC, "reason": "duplicate"})
    assert rejected.status_code == 200 and rejected.json()["outcome"] == "rejected"
    assert client.get("/api/replies").json() == []
    assert client.get("/api/erp/quotations").json() == []


def test_delete_removes_the_sandbox_and_the_cookie(api: Api) -> None:
    client = api.new_sandbox()
    tenant_id = api.sandbox_ids[0]
    client.post("/api/mailbox/send", json={"sample": "fr-order"})
    api.run_worker(tenant_id)

    deleted = client.delete("/api/sandbox")
    assert deleted.status_code == 204
    assert tenants.get(api.conn, tenant_id) is None
    assert api.conn.execute("SELECT count(*) FROM emails WHERE tenant_id = %s", (tenant_id,)).fetchone() == (0,)
    assert client.get("/api/sandbox").status_code == 401


def read_events(client: TestClient, query: str = "", last_event_id: int | None = None) -> list[dict]:
    headers = {"Last-Event-ID": str(last_event_id)} if last_event_id is not None else {}
    response = client.get(f"/api/events{query}", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text.startswith("retry: ")
    found = []
    for block in response.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith(":") and ": " in line)
        if "data" in lines:
            event = json.loads(lines["data"])
            assert int(lines["id"]) == event["seq"]  # the browser sends it back as Last-Event-ID
            found.append(event)
    return found


def test_events_need_a_cookie(api: Api) -> None:
    assert api.client().get("/api/events").status_code == 401


def test_the_event_stream_replays_the_run_step_by_step(api: Api) -> None:
    client = api.new_sandbox()
    email_id = client.post("/api/mailbox/send", json={"sample": "fr-order"}).json()["email_id"]
    api.run_worker(api.sandbox_ids[0])

    found = read_events(client)

    assert [(e["type"], e["node"]) for e in found] == [
        ("node_started", "classification"),
        ("node_finished", "classification"),
        ("node_started", "new_order"),
        ("node_finished", "new_order"),
        ("node_started", "resolve"),
        ("node_finished", "resolve"),
        ("node_started", "validate"),
        ("node_finished", "validate"),
        ("node_started", "review"),
        ("waiting", "review"),
    ]
    assert [e["seq"] for e in found] == list(range(1, len(found) + 1))
    assert all(e["email_id"] == email_id for e in found)
    assert found[1]["facts"]["label"] == "new_order"
    assert found[7]["facts"] == {"lines": 1, "total": 477.0, "issues": 0}
    body = "préparer"  # from the sample's body: never in an event
    assert body not in json.dumps(found, ensure_ascii=False)


def test_a_reconnect_continues_after_the_last_event_id(api: Api) -> None:
    client = api.new_sandbox()
    client.post("/api/mailbox/send", json={"sample": "fr-order"})
    api.run_worker(api.sandbox_ids[0])
    everything = read_events(client)

    assert read_events(client, last_event_id=everything[-2]["seq"]) == everything[-1:]
    assert read_events(client, query=f"?after={everything[-3]['seq']}") == everything[-2:]
    assert read_events(client, query="?after=1", last_event_id=everything[-2]["seq"]) == everything[-1:]


def test_another_sandbox_sees_none_of_the_events(api: Api) -> None:
    alice, bob = api.new_sandbox(), api.new_sandbox()
    alice.post("/api/mailbox/send", json={"sample": "fr-order"})
    api.run_worker(api.sandbox_ids[0])

    assert read_events(alice) != []
    assert read_events(bob) == []


def test_review_and_reply_actions_add_their_events(api: Api) -> None:
    client = api.new_sandbox()
    email_id = client.post("/api/mailbox/send", json={"sample": "fr-order"}).json()["email_id"]
    api.run_worker(api.sandbox_ids[0])
    before = read_events(client)[-1]["seq"]

    quotation = client.post(f"/api/reviews/{email_id}/approve", json=LEA).json()["erp_quotation_id"]
    after_review = read_events(client, last_event_id=before)
    finished = {e["node"]: e["facts"] for e in after_review if e["type"] == "node_finished"}
    assert finished["review"] == {
        "decision": "approve",
        "changes": 0,
        "total": 477.0,
        "by": "Léa",
        "role": "sales_assistant",
    }
    assert finished["write_draft"] == {"quotation": quotation, "action": "created"}
    assert (after_review[-1]["type"], after_review[-1]["node"]) == ("waiting", "reply_gate")

    client.post(f"/api/replies/{email_id}/send", json=LEA)
    last = read_events(client, last_event_id=after_review[-1]["seq"])
    assert last[-2]["facts"] == {"decision": "send"}
    assert last[-1]["type"] == "finished"


# --- personas, approval limit, four-eyes, audit (the fr-order sample: FA21011 at 159.00) ---


def _waiting_review(api: Api) -> tuple[TestClient, int]:
    client = api.new_sandbox()
    email_id = client.post("/api/mailbox/send", json={"sample": "fr-order"}).json()["email_id"]
    api.run_worker(api.sandbox_ids[0])
    return client, email_id


def _audit(client: TestClient, email_id: int) -> list[tuple[str, str, str | None]]:
    return [(e["actor"], e["action"], e["role"]) for e in client.get(f"/api/reviews/{email_id}/audit").json()]


def test_personas_lists_the_role_switcher(api: Api) -> None:
    body = api.new_sandbox().get("/api/personas").json()

    assert body["four_eyes_above"] == 1_000.0
    assert [(p["key"], p["role"], p["approval_limit"]) for p in body["personas"]] == [
        ("lea", "sales_assistant", 1_000.0),
        ("marc", "sales_manager", None),
    ]


def test_a_decision_without_a_known_persona_is_422(api: Api) -> None:
    client, email_id = _waiting_review(api)

    assert client.post(f"/api/reviews/{email_id}/approve", json={}).status_code == 422
    assert client.post(f"/api/reviews/{email_id}/approve", json={"persona": "root"}).status_code == 422
    assert client.get(f"/api/reviews/{email_id}").status_code == 200  # still waiting, nothing decided


def test_the_assistant_submits_above_her_limit_and_the_manager_approves(api: Api) -> None:
    client, email_id = _waiting_review(api)
    seven = {"changes": [{"line_index": 0, "quantity": 7}]}  # 7 x 159 = 1,113.00

    refused = client.post(f"/api/reviews/{email_id}/approve", json={**LEA, **seven})
    assert refused.status_code == 422
    assert "above your approval limit" in " ".join(refused.json()["errors"])

    submitted = client.post(f"/api/reviews/{email_id}/submit", json={**LEA, **seven})
    assert submitted.status_code == 200
    assert submitted.json()["outcome"] == "submitted" and submitted.json()["submitted_by"] == "Léa"
    review = client.get(f"/api/reviews/{email_id}").json()
    assert review["submitted_by"] == "Léa" and review["draft"]["total"] == 1_113.0
    assert client.get("/api/reviews").json()[0]["submitted_by"] == "Léa"

    changed = client.post(f"/api/reviews/{email_id}/approve", json={**MARC, **seven})
    assert changed.status_code == 422
    assert "four-eyes" in " ".join(changed.json()["errors"])

    approved = client.post(f"/api/reviews/{email_id}/approve", json=MARC)
    assert approved.status_code == 200 and approved.json()["outcome"] == "approved"
    [quotation] = client.get("/api/erp/quotations").json()
    assert quotation["total"] == 1_113.0

    client.post(f"/api/replies/{email_id}/discard", json=LEA)
    assert _audit(client, email_id) == [
        ("Léa", "refused", "sales_assistant"),
        ("Léa", "submitted", "sales_assistant"),
        ("Marc", "refused", "sales_manager"),
        ("Marc", "approved", "sales_manager"),
        ("Léa", "reply_discarded", "sales_assistant"),
    ]


def test_nobody_approves_their_own_submission_above_the_threshold(api: Api) -> None:
    client, email_id = _waiting_review(api)
    seven = {"changes": [{"line_index": 0, "quantity": 7}]}

    assert client.post(f"/api/reviews/{email_id}/submit", json={**MARC, **seven}).status_code == 200
    own = client.post(f"/api/reviews/{email_id}/approve", json=MARC)

    assert own.status_code == 422
    assert "submitted yourself" in " ".join(own.json()["errors"])


def test_the_audit_of_another_sandbox_is_empty(api: Api) -> None:
    alice, email_id = _waiting_review(api)
    alice.post(f"/api/reviews/{email_id}/reject", json={**MARC, "reason": "duplicate"})
    bob = api.new_sandbox()

    assert _audit(alice, email_id) == [("Marc", "rejected", "sales_manager")]
    assert bob.get(f"/api/reviews/{email_id}/audit").json() == []


# --- demo protection: captcha, per-IP and per-sandbox limits, the global LLM cap ---


def test_a_failed_captcha_creates_no_sandbox(api: Api) -> None:
    seen: list = []
    api.change(captcha=lambda token, ip: seen.append((token, ip)) is None and token == "good")
    client = api.client()

    refused = client.post("/api/sandboxes", json={"captcha": "bad"})
    created = client.post("/api/sandboxes", json={"captcha": "good"})

    assert refused.status_code == 403 and COOKIE_NAME not in refused.cookies
    assert created.status_code == 201
    api.sandbox_ids.append(created.json()["id"])
    assert seen == [("bad", "testclient"), ("good", "testclient")]


def test_one_network_gets_only_a_few_sandboxes_per_day(api: Api) -> None:
    api.change(sandboxes_per_ip_per_day=2)
    api.new_sandbox(), api.new_sandbox()

    third = api.client().post("/api/sandboxes")

    assert third.status_code == 429
    stored = usage.used(api.conn, "sandboxes_per_ip", api.hash_ip("testclient", utc_day(api.now)), utc_day(api.now))
    assert stored == 2


def test_a_sandbox_sends_only_a_few_emails_per_day(api: Api) -> None:
    api.change(emails_per_sandbox_per_day=2)
    client = api.new_sandbox()

    statuses = [client.post("/api/mailbox/send", json={"sample": "fr-order"}).status_code for _ in range(3)]

    assert statuses == [202, 202, 429]
    assert len(client.get("/api/emails").json()) == 2  # the refused one was never stored


def test_no_new_email_once_the_daily_llm_budget_is_spent(api: Api) -> None:
    api.change(llm_calls_per_day=0)
    client = api.new_sandbox()

    sent = client.post("/api/mailbox/send", json={"sample": "fr-order"})

    assert sent.status_code == 503
    assert "come back tomorrow" in sent.json()["detail"]
    assert client.get("/api/emails").json() == []
