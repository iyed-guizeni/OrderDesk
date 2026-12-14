import psycopg
import pytest

from orderdesk.catalogue.ports import NotADraft
from orderdesk.db.connection import connect
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.domain.quotation import QuotationLine, QuotationRequest, orderdesk_origin
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT

pytestmark = pytest.mark.integration


def _request(email_id: int) -> QuotationRequest:
    return QuotationRequest(
        origin=orderdesk_origin(TEST_TENANT, email_id),
        customer_id=51,
        client_ref="PO-1",
        lines=[
            QuotationLine(code="TEST-1", quantity=2, unit_price=12.25),
            QuotationLine(code="TEST-2", quantity=3, unit_price=None),
        ],
    )


def test_write_read_and_different_origins(conn: psycopg.Connection, database_url: str) -> None:
    drafts = PostgresDrafts(conn, TEST_TENANT)
    first = drafts.create_draft_quotation(_request(101))

    stored = drafts.get_quotation(first)
    assert stored is not None
    request, state = stored
    assert state == "draft"
    assert request.origin == orderdesk_origin(TEST_TENANT, 101)
    assert [line.code for line in request.lines] == ["TEST-1", "TEST-2"]

    second = drafts.create_draft_quotation(_request(102))
    assert second != first


def test_two_connections_write_same_origin_once(conn: psycopg.Connection, database_url: str) -> None:
    second_conn = connect(database_url)
    try:
        first_id = PostgresDrafts(conn, TEST_TENANT).create_draft_quotation(_request(103))
        second_id = PostgresDrafts(second_conn, TEST_TENANT).create_draft_quotation(_request(103))
        assert first_id == second_id
        id_text = first_id.removeprefix("DRAFT-")
        row = conn.execute(
            "SELECT count(*) FROM demo_quotation_lines WHERE quotation_id = %s",
            (int(id_text),),
        ).fetchone()
        assert row == (2,)
    finally:
        second_conn.close()


def test_other_tenant_is_rejected_and_hidden(conn: psycopg.Connection) -> None:
    test_drafts = PostgresDrafts(conn, TEST_TENANT)
    test_id = test_drafts.create_draft_quotation(_request(104))

    other_drafts = PostgresDrafts(conn, OTHER_TEST_TENANT)
    with pytest.raises(ValueError):
        other_drafts.create_draft_quotation(_request(104))
    assert other_drafts.get_quotation(test_id) is None


def test_a_draft_is_amended_then_cancelled_never_another_customers(conn: psycopg.Connection) -> None:
    drafts = PostgresDrafts(conn, TEST_TENANT)
    quotation_id = drafts.create_draft_quotation(_request(105))

    drafts.update_draft_quotation(quotation_id, 51, [QuotationLine(code="TEST-3", quantity=7, unit_price=1.5)])
    drafts.update_draft_quotation(quotation_id, 51, [QuotationLine(code="TEST-3", quantity=7, unit_price=1.5)])
    request, state = drafts.get_quotation(quotation_id)
    assert (state, [(line.code, line.quantity) for line in request.lines]) == ("draft", [("TEST-3", 7)])

    with pytest.raises(NotADraft):
        drafts.cancel_draft_quotation(quotation_id, 52)  # another customer
    with pytest.raises(NotADraft):
        PostgresDrafts(conn, OTHER_TEST_TENANT).cancel_draft_quotation(quotation_id, 51)  # another tenant

    drafts.cancel_draft_quotation(quotation_id, 51)
    drafts.cancel_draft_quotation(quotation_id, 51)  # idempotent
    assert drafts.get_quotation(quotation_id)[1] == "cancel"
    with pytest.raises(NotADraft):
        drafts.update_draft_quotation(quotation_id, 51, [QuotationLine(code="TEST-3", quantity=1)])


def test_a_confirmed_order_id_is_never_a_draft(conn: psycopg.Connection) -> None:
    with pytest.raises(NotADraft):
        PostgresDrafts(conn, TEST_TENANT).cancel_draft_quotation("SO-2291", 51)
