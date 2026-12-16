"""Amendments and cancellations through the whole graph: link, Linker agent, read changes, review, ERP write, reply.
Only a DRAFT quotation is ever changed, and only after a person approves."""

import itertools

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.orders import LineChangeRequest, OrderChanges
from orderdesk.workflow.graph import build_graph
from tests.factories import make_email
from tests.fakes import FakeLLM, FakeStorage
from tests.unit.test_link import DURAND, catalogue_with_draft

PROFILE = "Rivalia sells taps and shower systems."
DURAND_EMAIL = "achats@plomberie-durand.example"
_ids = itertools.count()


def classified_as(label: str) -> FakeLLM:
    return FakeLLM(EmailClassification(evidence="the client's words", label=label, confidence="high"))


def call(name: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"link-{next(_ids)}"}])


class FakeAgentLLM:
    def __init__(self, *answers) -> None:
        self.llm = FakeLLM(*answers)
        self.bound: list[str] = []

    def bind_tools(self, tools) -> "FakeAgentLLM":
        self.bound = [t.name for t in tools]
        return self

    def invoke(self, messages):
        answer = self.llm.invoke(list(messages))
        return answer.model_copy(update={"id": None}) if isinstance(answer, AIMessage) else answer  # a new id each time


class NoAgent:
    def bind_tools(self, tools):
        raise AssertionError("the agent must not run in this test")


NEW_FINISH = OrderChanges(
    evidence="passer les colonnes en noir mat",
    cancel_whole_order=False,
    changes=[
        LineChangeRequest(
            evidence="les colonnes de douche Velona en noir mat",
            action="replace_product",
            line=2,
            product_text="Colonne de douche thermostatique Velona noir mat",
        )
    ],
)
CANCEL_ALL = OrderChanges(evidence="please cancel our order", cancel_whole_order=True, changes=[])


def run(label: str, body: str, changes_llm: FakeLLM | None = None, agent=None, subject: str = "Commande"):
    catalogue = catalogue_with_draft()
    graph = build_graph(
        classified_as(label),
        FakeLLM(None),  # extract: never called for an amendment
        FakeLLM(None),
        agent or NoAgent(),
        PROFILE,
        FakeStorage(),
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=InMemorySaver(),
        changes_llm=changes_llm or FakeLLM(None),
    )
    config = {"configurable": {"thread_id": f"amend-{next(_ids)}"}}
    email = make_email(sender=DURAND_EMAIL, subject=subject, body=body)
    result = graph.invoke({"email": email}, config)
    return graph, config, catalogue, result


def interrupt_value(graph, config) -> dict:
    snapshot = graph.get_state(config)
    [task] = [task for task in snapshot.tasks if task.interrupts]
    return task.interrupts[0].value


def test_an_amendment_naming_a_draft_is_reviewed_then_written_and_confirmed() -> None:
    graph, config, catalogue, result = run("amendment", "Pour DUR-1203, les colonnes en noir mat.", FakeLLM(NEW_FINISH))

    assert result["linked_order"].found_by == "reference"
    review = interrupt_value(graph, config)
    assert review["kind"] == "review"
    assert review["change"]["kind"] == "amend" and review["change"]["order"]["order_id"] == "DRAFT-0001"
    assert [line["product"]["code"] for line in review["draft"]["lines"]] == ["FA21011", "FV31011"]

    after = graph.invoke(Command(resume={"action": "approve", "reviewer": "marc"}), config)

    assert after["erp_quotation_id"] == "DRAFT-0001"
    assert [line.code for line in catalogue.draft_quotations["DRAFT-0001"].lines] == ["FA21011", "FV31011"]
    assert len(catalogue.draft_quotations) == 1  # changed in place, no new quotation
    reply = interrupt_value(graph, config)["reply"]
    assert reply["kind"] == "amended"
    assert "DRAFT-0001" in reply["body"] and "FV31011" in reply["body"]


def test_a_cancellation_by_po_cancels_the_draft_after_approval() -> None:
    graph, config, catalogue, _ = run("cancellation", "Please cancel PO DUR-1203.", FakeLLM(CANCEL_ALL))

    review = interrupt_value(graph, config)
    assert review["change"]["kind"] == "cancel"

    graph.invoke(Command(resume={"action": "approve", "reviewer": "marc"}), config)

    assert catalogue.draft_state("DRAFT-0001") == "cancelled"
    reply = interrupt_value(graph, config)["reply"]
    assert reply["kind"] == "cancelled" and "DRAFT-0001" in reply["body"]


def test_a_cancellation_takes_no_line_changes() -> None:
    graph, config, catalogue, _ = run("cancellation", "Please cancel PO DUR-1203.", FakeLLM(CANCEL_ALL))

    graph.invoke(
        Command(resume={"action": "approve", "reviewer": "marc", "changes": [{"line_index": 0, "quantity": 1}]}),
        config,
    )

    review = interrupt_value(graph, config)
    assert review["kind"] == "review"
    assert review["errors"] == ["a cancellation takes no line changes: approve or reject it"]
    assert catalogue.draft_state("DRAFT-0001") == "draft"


def test_a_confirmed_order_is_never_changed_a_colleague_gets_a_note_naming_it() -> None:
    graph, config, catalogue, result = run("amendment", "Sur la commande SO-1042, mettez 6 colonnes.")

    note = result["handoff"]
    assert (note.order_id, note.order_state, note.written_by) == ("SO-1042", "confirmed", "code")
    assert result.get("draft_order") is None
    reply = interrupt_value(graph, config)["reply"]
    assert reply["kind"] == "acknowledgement"
    assert [line.quantity for line in catalogue.draft_quotations["DRAFT-0001"].lines] == [3, 2]


def test_a_vague_amendment_is_linked_by_the_agent() -> None:
    agent = FakeAgentLLM(
        call("find_orders_with_product", text="colonnes de douche Velona"),
        call("LinkProposal", evidence="DRAFT-0001 | draft | colonnes de douche chrome", order_id="DRAFT-0001"),
    )
    graph, config, _, result = run(
        "amendment", "Sur notre dernière commande, les colonnes en noir mat.", FakeLLM(NEW_FINISH), agent
    )

    assert sorted(agent.bound) == ["LinkProposal", "find_orders_with_product", "get_order", "list_orders"]
    assert result["linked_order"].found_by == "agent"
    assert interrupt_value(graph, config)["change"]["found_by"] == "agent"


def test_an_agent_answer_that_fails_the_checks_goes_to_a_colleague() -> None:
    agent = FakeAgentLLM(call("LinkProposal", evidence="SO-1051 | confirmed", order_id="SO-1051"))  # Bathhouse's

    _, _, _, result = run("amendment", "Changez ma dernière commande.", agent=agent)

    assert result.get("linked_order") is None
    assert result["handoff"].order_note == "'SO-1051' is not an order of this client"


def test_an_unknown_sender_goes_to_a_colleague_without_the_agent() -> None:
    catalogue = catalogue_with_draft()
    graph = build_graph(
        classified_as("cancellation"),
        FakeLLM(None),
        FakeLLM(None),
        NoAgent(),
        PROFILE,
        FakeStorage(),
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "unknown-sender"}}

    result = graph.invoke({"email": make_email(sender="someone@else.example", body="cancel DUR-1203")}, config)

    assert result["handoff"].order_note == "the sender is not a known client"
    assert catalogue.draft_state("DRAFT-0001") == "draft"


def test_the_customer_on_the_draft_is_the_sender() -> None:
    graph, config, _, _ = run("amendment", "Pour DUR-1203, les colonnes en noir mat.", FakeLLM(NEW_FINISH))

    assert interrupt_value(graph, config)["draft"]["customer_id"] == DURAND.id


SAME_AS_USUAL = OrderChanges(
    evidence="ajoutez 10 cartouches comme d'habitude",
    cancel_whole_order=False,
    changes=[
        LineChangeRequest(
            evidence="10 cartouches comme d'habitude",
            action="add_line",
            quantity=10,
            product_text="cartouches",
            reference_text="comme d'habitude",
        )
    ],
)


def test_an_added_line_as_usual_is_found_by_the_resolver_agent_in_past_orders() -> None:
    agent = FakeAgentLLM(
        call("find_past_orders", limit=3),
        call(
            "AgentProposal",
            evidence="SO-1042 | 2026-10-15 | PR-C35 | Cartouche céramique 35 mm | qty 10",
            source="past_order",
            source_order_id="SO-1042",
            code="PR-C35",
        ),
    )
    graph, config, _, result = run(
        "amendment", "Pour DUR-1203, ajoutez 10 cartouches comme d'habitude.", FakeLLM(SAME_AS_USUAL), agent
    )

    assert "find_past_orders" in agent.bound  # the same Resolver agent as for new orders
    review = interrupt_value(graph, config)
    added = review["draft"]["lines"][-1]
    assert (added["product"]["code"], added["quantity"], added["change"]) == ("PR-C35", 10, "added")
    assert [line["change"] for line in review["draft"]["lines"]] == ["kept", "kept", "added"]
    assert result["resolved_order"].lines[-1].method == "agent"


def test_an_unclear_new_product_goes_to_the_choose_step_like_a_new_order() -> None:
    from orderdesk.domain.resolution import CandidateChoice

    unclear = OrderChanges(
        evidence="ajoutez 4 cartouches",
        cancel_whole_order=False,
        changes=[LineChangeRequest(evidence="4 cartouches", action="add_line", quantity=4, product_text="cartouches")],
    )
    catalogue = catalogue_with_draft()
    choose = FakeLLM(CandidateChoice(evidence="cartouches 35 mm", code="PR-C35"))
    graph = build_graph(
        classified_as("amendment"),
        FakeLLM(None),
        choose,
        NoAgent(),
        PROFILE,
        FakeStorage(),
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=InMemorySaver(),
        changes_llm=FakeLLM(unclear),
    )
    config = {"configurable": {"thread_id": "amend-choose"}}

    graph.invoke({"email": make_email(sender=DURAND_EMAIL, body="Pour DUR-1203, ajoutez 4 cartouches.")}, config)

    assert choose.calls  # the LLM choice step ran on the two cartridges
    assert interrupt_value(graph, config)["draft"]["lines"][-1]["product"]["code"] == "PR-C35"


def test_a_refused_change_tells_the_client_the_order_stays_as_it_was() -> None:
    graph, config, catalogue, _ = run("amendment", "Pour DUR-1203, les colonnes en noir mat.", FakeLLM(NEW_FINISH))

    graph.invoke(
        Command(resume={"action": "reject", "reviewer": "marc", "reason": "cannot_fulfil", "notify_client": True}),
        config,
    )

    reply = interrupt_value(graph, config)["reply"]
    assert reply["kind"] == "change_refused"
    assert "DRAFT-0001 reste inchangée" in reply["body"] or "DRAFT-0001 stays as it was" in reply["body"]
    assert "donner suite à cette commande" not in reply["body"]  # not the refusal of a new order
    assert [line.code for line in catalogue.draft_quotations["DRAFT-0001"].lines] == ["FA21011", "FV31010"]


def test_a_refused_cancellation_says_the_order_remains() -> None:
    graph, config, catalogue, _ = run("cancellation", "Please cancel PO DUR-1203.", FakeLLM(CANCEL_ALL))

    graph.invoke(
        Command(resume={"action": "reject", "reviewer": "marc", "reason": "other", "notify_client": True}), config
    )

    body = interrupt_value(graph, config)["reply"]["body"]
    assert "DRAFT-0001" in body and ("reste enregistrée" in body or "remains in place" in body)
    assert catalogue.draft_state("DRAFT-0001") == "draft"


def test_a_refused_change_without_notifying_the_client_ends_quietly() -> None:
    graph, config, catalogue, _ = run("amendment", "Pour DUR-1203, les colonnes en noir mat.", FakeLLM(NEW_FINISH))

    result = graph.invoke(
        Command(resume={"action": "reject", "reviewer": "marc", "reason": "other", "notify_client": False}), config
    )

    assert result.get("reply_draft") is None
    assert not graph.get_state(config).next  # finished: no reply, the draft unchanged
    assert [line.code for line in catalogue.draft_quotations["DRAFT-0001"].lines] == ["FA21011", "FV31010"]
