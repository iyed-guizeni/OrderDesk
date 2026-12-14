"""Finding the order an amendment or a cancellation is about: references in code, the Linker agent's tools,
and the code checks on its answer."""

import datetime

import pytest

from orderdesk.agents.linker_tools import make_linker_tools
from orderdesk.catalogue.ports import NotADraft
from orderdesk.checks.link import check_link_proposal, orders_named_in, reference_keys
from orderdesk.domain.orders import LinkProposal
from orderdesk.domain.quotation import QuotationLine, QuotationRequest
from orderdesk.profiles.packs import get_pack, make_pack_catalogue
from orderdesk.profiles.rivalia import RIVALIA_CUSTOMERS

TODAY = datetime.date(2026, 12, 14)
DURAND = RIVALIA_CUSTOMERS["achats@plomberie-durand.example"]
BATHHOUSE = RIVALIA_CUSTOMERS["orders@bathhouse-supply.example"]


def catalogue_with_draft():
    """The Rivalia pack, plus one OrderDesk draft for Durand (DRAFT-0001: 3 FA21011, 2 FV31010, ref DUR-1203)."""
    catalogue = make_pack_catalogue(get_pack("rivalia"))
    catalogue._today = lambda: TODAY
    catalogue.create_draft_quotation(
        QuotationRequest(
            origin="OrderDesk 1-1",
            customer_id=DURAND.id,
            client_ref="DUR-1203",
            lines=[QuotationLine(code="FA21011", quantity=3), QuotationLine(code="FV31010", quantity=2)],
        )
    )
    return catalogue


def test_reference_keys_join_neighbouring_words_and_drop_short_ones() -> None:
    keys = reference_keys("Annulez la PO 5581 et le devis DRAFT-0003, 12 pièces")

    assert {"5581", "PO5581", "DRAFT0003"} <= keys
    assert "12" not in keys


def test_an_order_is_named_by_its_id_or_by_the_client_po() -> None:
    orders = catalogue_with_draft().client_orders(DURAND.id, 20)

    assert [o.order_id for o in orders_named_in("Concernant DRAFT 0001 :", orders)] == ["DRAFT-0001"]
    assert [o.order_id for o in orders_named_in("notre réf. DUR-1203", orders)] == ["DRAFT-0001"]
    assert [o.order_id for o in orders_named_in("la commande SO-1042", orders)] == ["SO-1042"]
    assert orders_named_in("ma dernière commande", orders) == []


def test_client_orders_list_drafts_first_then_confirmed_orders() -> None:
    orders = catalogue_with_draft().client_orders(DURAND.id, 20)

    assert [(o.order_id, o.state) for o in orders] == [
        ("DRAFT-0001", "draft"),
        ("SO-1042", "confirmed"),
        ("SO-0988", "confirmed"),
    ]
    assert orders[0].lines[1].name == "Colonne de douche thermostatique Velona"


def test_another_clients_orders_are_never_listed() -> None:
    catalogue = catalogue_with_draft()

    assert "DRAFT-0001" not in [o.order_id for o in catalogue.client_orders(BATHHOUSE.id, 20)]
    assert catalogue.get_client_order(BATHHOUSE.id, "DRAFT-0001") is None


def test_the_agent_answer_must_be_this_clients_order_and_cited_in_its_evidence() -> None:
    catalogue = catalogue_with_draft()

    def check(order_id: str, evidence: str = "DRAFT-0001 | draft | ...") -> str | None:
        proposal = LinkProposal(evidence=evidence, order_id=order_id)
        return check_link_proposal(proposal, DURAND, catalogue)[1]

    assert check("DRAFT-0001") is None
    assert check("NONE") == "the agent found no order that clearly fits"
    assert check("SO-1051") == "'SO-1051' is not an order of this client"  # Bathhouse's order
    assert check("DRAFT-0001", evidence="the last one") == "the evidence does not cite DRAFT-0001"


def test_linker_tools_show_state_and_lines_and_find_by_product() -> None:
    tools = {tool.name: tool for tool in make_linker_tools(catalogue_with_draft(), DURAND)}

    listed = tools["list_orders"].invoke({"limit": 2})
    found = tools["find_orders_with_product"].invoke({"text": "colonnes de douche Velona"})

    assert listed.splitlines()[0].startswith("DRAFT-0001 | draft | 2026-12-14 | client ref DUR-1203 | 3 x FA21011")
    assert len(listed.splitlines()) == 2
    assert [row.split(" | ")[0] for row in found.splitlines()] == ["DRAFT-0001", "SO-1042"]
    assert "no order 'SO-1051'" in tools["get_order"].invoke({"order_id": "SO-1051"})


def test_linker_tools_take_no_customer_argument() -> None:
    for tool in make_linker_tools(catalogue_with_draft(), DURAND):
        assert not {"customer", "customer_id"} & set(tool.args)


def test_memory_drafts_are_updated_and_cancelled_never_confirmed_orders() -> None:
    catalogue = catalogue_with_draft()

    catalogue.update_draft_quotation("DRAFT-0001", DURAND.id, [QuotationLine(code="FA21011", quantity=4)])
    assert [line.quantity for line in catalogue.get_client_order(DURAND.id, "DRAFT-0001").lines] == [4]

    with pytest.raises(NotADraft):
        catalogue.update_draft_quotation("SO-1042", DURAND.id, [QuotationLine(code="FA21011", quantity=1)])
    with pytest.raises(NotADraft):
        catalogue.cancel_draft_quotation("DRAFT-0001", BATHHOUSE.id)

    catalogue.cancel_draft_quotation("DRAFT-0001", DURAND.id)
    catalogue.cancel_draft_quotation("DRAFT-0001", DURAND.id)  # idempotent
    assert catalogue.get_client_order(DURAND.id, "DRAFT-0001").state == "cancelled"
    with pytest.raises(NotADraft):
        catalogue.update_draft_quotation("DRAFT-0001", DURAND.id, [QuotationLine(code="FA21011", quantity=1)])
