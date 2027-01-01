"""The business duplicate check (checks/duplicates.py) and its last run before the ERP write (write_draft)."""

import datetime

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from orderdesk.catalogue.memory import MemoryCatalogue
from orderdesk.checks.duplicates import find_duplicates, order_duplicates
from orderdesk.domain.catalogue import Customer, PastOrder, PastOrderLine, Product
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.draft import DraftLine, DraftOrder, OrderIssue
from orderdesk.domain.extraction import ExtractedLine, ExtractedOrder, ProductInfo
from orderdesk.domain.orders import ClientOrder
from orderdesk.domain.quotation import QuotationLine, QuotationRequest, orderdesk_origin
from orderdesk.workflow.graph import build_graph
from orderdesk.workflow.state import WorkflowState
from orderdesk.workflow.validate import utc_today
from orderdesk.workflow.write_draft import after_write_draft, make_write_draft_node
from tests.factories import make_email
from tests.fakes import FakeLLM, FakeStorage

TODAY = datetime.date(2026, 12, 28)
CUSTOMER = Customer(id=2, name="Plomberie Durand")
SENDER = "achats@plomberie-durand.example"
TAP = Product(code="FA21011", name="Mitigeur lavabo Arvea", family="Mitigeur lavabo", list_price=159.0)
COLUMN = Product(code="FV31010", name="Colonne de douche Velona", family="Colonne de douche", list_price=429.0)


def _order(order_id: str, *, state="draft", days_ago=0, po=None, lines=(("FA21011", 3), ("FV31010", 2))):
    return ClientOrder(
        order_id=order_id,
        state=state,
        date=TODAY - datetime.timedelta(days=days_ago),
        client_ref=po,
        lines=[PastOrderLine(code=code, name=code, quantity=qty) for code, qty in lines],
    )


SAME_LINES = [("FA21011", 3.0), ("FV31010", 2.0)]


# --- the rule ---------------------------------------------------------------------------------------------------


def test_the_same_po_as_a_draft_blocks() -> None:
    issues = find_duplicates("dur-1203", SAME_LINES, [_order("DRAFT-0001", po="DUR-1203")], TODAY)

    assert issues == [
        OrderIssue(kind="po_already_used", detail="PO dur-1203 is already on DRAFT-0001", order_id="DRAFT-0001")
    ]
    draft = DraftOrder(customer_id=2, po_number="dur-1203", lines=[], order_issues=issues, total=0)
    assert draft.blocking == issues


def test_a_cancelled_draft_does_not_count() -> None:
    orders = [_order("DRAFT-0001", state="cancelled", po="DUR-1203")]
    assert find_duplicates("DUR-1203", SAME_LINES, orders, TODAY) == []
    assert find_duplicates(None, SAME_LINES, orders, TODAY) == []


def test_the_same_lines_without_a_po_are_only_a_warning() -> None:
    issues = find_duplicates(None, SAME_LINES, [_order("DRAFT-0001", days_ago=1)], TODAY)

    assert [(issue.kind, issue.order_id) for issue in issues] == [("possible_duplicate", "DRAFT-0001")]
    assert "yesterday" in issues[0].detail
    draft = DraftOrder(customer_id=2, po_number=None, lines=[], order_issues=issues, total=0)
    assert draft.blocking == []  # a person decides: a client can really order the same thing twice


def test_the_line_order_does_not_matter_but_quantities_and_age_do() -> None:
    assert find_duplicates(None, list(reversed(SAME_LINES)), [_order("SO-1")], TODAY) != []
    assert find_duplicates(None, [("FA21011", 4.0), ("FV31010", 2.0)], [_order("SO-1")], TODAY) == []
    assert find_duplicates(None, SAME_LINES, [_order("SO-1", days_ago=3)], TODAY) == []  # older than 2 days


def test_a_new_po_tells_two_identical_orders_apart() -> None:
    orders = [_order("DRAFT-0001", po="DUR-1203")]
    assert find_duplicates("DUR-1204", SAME_LINES, orders, TODAY) == []


def test_an_unresolved_line_or_an_unknown_customer_checks_nothing() -> None:
    assert find_duplicates(None, None, [_order("DRAFT-0001")], TODAY) == []
    catalogue = MemoryCatalogue([TAP])
    draft = DraftOrder(customer_id=None, po_number="DUR-1203", lines=[], total=0)
    assert order_duplicates(draft, catalogue, catalogue, TODAY) == []


def test_an_old_confirmed_order_with_the_po_is_still_found() -> None:
    old = PastOrder(
        order_id="SO-0007",
        date=datetime.date(2024, 1, 5),
        client_ref="DUR-1203",
        lines=[PastOrderLine(code="FA21011", name="Tap", quantity=1)],
    )
    catalogue = MemoryCatalogue([TAP], past_orders={2: [old]})
    draft = DraftOrder(customer_id=2, po_number="DUR-1203", lines=[], total=0)

    issues = order_duplicates(draft, catalogue, catalogue, TODAY)

    assert [issue.order_id for issue in issues] == ["SO-0007"]


def test_another_customers_draft_is_never_a_duplicate() -> None:
    catalogue = MemoryCatalogue([TAP], today=lambda: TODAY)
    catalogue.create_draft_quotation(
        QuotationRequest(
            origin=orderdesk_origin(999, 1),
            customer_id=1,
            client_ref="DUR-1203",
            lines=[QuotationLine(code="FA21011", quantity=3, unit_price=159.0)],
        )
    )
    draft = DraftOrder(customer_id=2, po_number="DUR-1203", lines=[], total=0)

    assert order_duplicates(draft, catalogue, catalogue, TODAY) == []


# --- the whole workflow: the 10:00 / 10:01 case ----------------------------------------------------------------


def _graph(catalogue: MemoryCatalogue, po: str | None):
    lines = [
        ExtractedLine(raw_text="3 FA21011", quantity=3, product=ProductInfo(kind="named", code_as_written="FA21011")),
        ExtractedLine(raw_text="2 FV31010", quantity=2, product=ProductInfo(kind="named", code_as_written="FV31010")),
    ]
    extracted = ExtractedOrder(po_number=po, lines=lines)
    classify = FakeLLM(
        *[EmailClassification(evidence="Merci de nous préparer", label="new_order", confidence="high")] * 2
    )
    return build_graph(
        classify,
        FakeLLM(extracted, extracted),
        FakeLLM(None),
        None,
        "A tap distributor.",
        FakeStorage(),
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        catalogue,
        checkpointer=InMemorySaver(),
    )


def _two_waiting_emails(po: str | None):
    """Emails A and B with the same order both arrive and wait for review before anyone approves.

    The whole graph reads the real date (build_graph takes no clock), so the catalogue must date its drafts with the
    same clock: a fixed TODAY makes DRAFT-0001 look days old once the calendar moves on, and the duplicate is missed.
    """
    catalogue = MemoryCatalogue([TAP, COLUMN], {SENDER: CUSTOMER}, today=utc_today)
    graph = _graph(catalogue, po)
    a = {"configurable": {"thread_id": "email-a"}}
    b = {"configurable": {"thread_id": "email-b"}}
    first = graph.invoke({"email": make_email(email_id=1, sender=SENDER)}, a)
    second = graph.invoke({"email": make_email(email_id=2, sender=SENDER)}, b)
    assert first["draft_order"].order_issues == []
    assert second["draft_order"].order_issues == []  # at 10:01, A was not written yet: Validate saw nothing
    return catalogue, graph, a, b


APPROVE = {"action": "approve", "reviewer": "marc"}


def test_a_po_written_while_the_order_waited_sends_it_back_to_review() -> None:
    catalogue, graph, a, b = _two_waiting_emails(po="DUR-1203")

    graph.invoke(Command(resume=APPROVE), a)  # 10:05: A approved and written
    after = graph.invoke(Command(resume=APPROVE), b)  # 10:06: B approved, but the re-check finds DRAFT-0001

    assert list(catalogue.draft_quotations) == ["DRAFT-0001"]  # B was NOT written
    assert after.get("erp_quotation_id") is None
    pause = after["__interrupt__"][0].value
    assert pause["kind"] == "review"
    assert pause["errors"] == [
        "Not written to the ERP: PO DUR-1203 is already on DRAFT-0001, written while this email waited."
    ]
    assert [issue["kind"] for issue in pause["draft"]["order_issues"]] == ["po_already_used"]

    again = graph.invoke(Command(resume=APPROVE), b)  # approving again is refused: the PO issue blocks
    assert again["__interrupt__"][0].value["errors"] == ["PO DUR-1203 is already on DRAFT-0001"]

    done = graph.invoke(Command(resume={"action": "reject", "reviewer": "marc", "reason": "duplicate"}), b)
    assert "__interrupt__" not in done or done["__interrupt__"][0].value["kind"] == "reply"
    assert list(catalogue.draft_quotations) == ["DRAFT-0001"]


def test_same_lines_without_a_po_ask_once_then_the_reviewer_decides() -> None:
    catalogue, graph, a, b = _two_waiting_emails(po=None)

    graph.invoke(Command(resume=APPROVE), a)
    after = graph.invoke(Command(resume=APPROVE), b)
    pause = after["__interrupt__"][0].value
    assert pause["kind"] == "review" and list(catalogue.draft_quotations) == ["DRAFT-0001"]
    assert [issue["kind"] for issue in pause["draft"]["order_issues"]] == ["possible_duplicate"]

    written = graph.invoke(Command(resume=APPROVE), b)  # the warning was seen: a real second order is allowed

    assert written["erp_quotation_id"] == "DRAFT-0002"


def test_validate_already_warns_when_the_first_order_was_written() -> None:
    catalogue = MemoryCatalogue([TAP, COLUMN], {SENDER: CUSTOMER}, today=utc_today)  # same clock as the graph
    graph = _graph(catalogue, po="DUR-1203")
    a = {"configurable": {"thread_id": "email-a"}}
    graph.invoke({"email": make_email(email_id=1, sender=SENDER)}, a)
    graph.invoke(Command(resume=APPROVE), a)

    second = graph.invoke({"email": make_email(email_id=2, sender=SENDER)}, {"configurable": {"thread_id": "b"}})

    assert [issue.kind for issue in second["draft_order"].order_issues] == ["po_already_used"]


# --- write_draft on its own --------------------------------------------------------------------------------------


def _approved(po: str | None, issues: list[OrderIssue] | None = None) -> DraftOrder:
    line = DraftLine(
        line_index=0, raw_text="3 taps", quantity=3, unit=None, product=TAP, unit_price=159.0, line_total=477.0
    )
    return DraftOrder(customer_id=2, po_number=po, lines=[line], order_issues=issues or [], total=477.0)


def _state(approved: DraftOrder, email_id: int) -> WorkflowState:
    return WorkflowState(email=make_email(email_id=email_id), draft_order=approved, approved_order=approved)


def test_a_retry_after_a_crash_finds_its_own_quotation_not_a_duplicate() -> None:
    catalogue = MemoryCatalogue([TAP], today=lambda: TODAY)
    node = make_write_draft_node(catalogue, catalogue, catalogue, today=lambda: TODAY)

    first = node(_state(_approved("DUR-1203"), email_id=5))
    retry = node(_state(_approved("DUR-1203"), email_id=5))  # same email: same origin

    assert first["erp_quotation_id"] == retry["erp_quotation_id"] == "DRAFT-0001"
    assert after_write_draft(_state(_approved("DUR-1203"), 5).model_copy(update=retry)) == "learn"


def test_a_warning_already_seen_at_review_does_not_send_it_back() -> None:
    catalogue = MemoryCatalogue([TAP], today=lambda: TODAY)
    node = make_write_draft_node(catalogue, catalogue, catalogue, today=lambda: TODAY)
    node(_state(_approved(None), email_id=1))
    seen = OrderIssue(kind="possible_duplicate", detail="Possible duplicate of DRAFT-0001", order_id="DRAFT-0001")

    update = node(_state(_approved(None, [seen]), email_id=2))

    assert update["erp_quotation_id"] == "DRAFT-0002"
    assert not update.get("review_notice")
