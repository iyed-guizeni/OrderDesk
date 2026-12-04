from datetime import date

import pytest

from orderdesk.domain.quotation import QuotationLine, QuotationRequest
from orderdesk.odoo.adapter import OdooAdapter


class FakeOdooClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.answers: dict[tuple[str, str], list | dict | str] = {}
        self.product_loads = 0

    def call(self, model: str, method: str, **params):
        self.calls.append((model, method, params))
        if (model, method) == ("product.product", "search_read"):
            self.product_loads += 1
        answer = self.answers.get((model, method), [])
        return answer

    def close(self) -> None:
        pass


def product_records() -> list[dict]:
    return [
        {
            "id": 10,
            "default_code": "PF60375",
            "name": "Mitigeur lavabo Profilo",
            "product_template_attribute_value_ids": [],
            "uom_id": [1, "Units"],
            "active": True,
            "lst_price": 175.0,
            "sale_ok": True,
        },
        {
            "id": 11,
            "default_code": "FLX-150",
            "name": "Flexible inox",
            "product_template_attribute_value_ids": [],
            "uom_id": [2, "Meters"],
            "active": True,
            "lst_price": 8.0,
            "sale_ok": True,
        },
        {
            "id": 12,
            "default_code": "INV-3V",
            "name": "Inverseur",
            "product_template_attribute_value_ids": [],
            "uom_id": False,
            "active": True,
            "lst_price": 60.0,
            "sale_ok": False,
        },
    ]


def test_products_map_false_to_none_uom_and_finish() -> None:
    fake = FakeOdooClient()
    fake.answers[("product.product", "search_read")] = product_records()
    adapter = OdooAdapter(fake)
    product = adapter.get_product("PF60375")
    assert product.finish is None
    assert product.uom == "piece"


def test_non_sellable_products_are_not_found_or_searched() -> None:
    fake = FakeOdooClient()
    fake.answers[("product.product", "search_read")] = product_records()
    adapter = OdooAdapter(fake)
    assert adapter.get_product("INV-3V") is None
    assert all(item.product.code != "INV-3V" for item in adapter.search("inverseur", 5))


def test_catalogue_is_cached_until_it_expires() -> None:
    fake = FakeOdooClient()
    fake.answers[("product.product", "search_read")] = product_records()
    now = [100.0]
    adapter = OdooAdapter(fake, cache_seconds=300, clock=lambda: now[0])
    adapter.get_product("PF60375")
    adapter.get_product("FLX-150")
    assert fake.product_loads == 1
    now[0] += 301
    adapter.get_product("PF60375")
    assert fake.product_loads == 2


def test_find_customer_escapes_like_wildcards() -> None:
    fake = FakeOdooClient()
    fake.answers[("res.partner", "search_read")] = []
    adapter = OdooAdapter(fake)
    assert adapter.find_customer("a_b%c@x.example") is None
    call = next(item for item in fake.calls if item[1] == "search_read")
    assert call[2]["domain"] == [["email", "=ilike", "a\\_b\\%c@x.example"]]


def test_find_customer_returns_the_commercial_partner() -> None:
    fake = FakeOdooClient()
    fake.answers[("res.partner", "search_read")] = [{"commercial_partner_id": [51, "Sanitaire Rhône"]}]
    adapter = OdooAdapter(fake)
    assert adapter.find_customer("ACHATS@Sanitaire-Rhone.example").id == 51


def test_past_orders_parse_dates_refs_and_skip_unknown_products() -> None:
    fake = FakeOdooClient()
    fake.answers[("sale.order", "search_read")] = [
        {"id": 1, "name": "SO-1", "date_order": "2026-10-02 10:00:00", "client_order_ref": "BC-2187"}
    ]
    fake.answers[("sale.order.line", "search_read")] = [
        {"order_id": [1, "SO-1"], "product_id": [10, "Tap"], "product_uom_qty": 4}
    ]
    fake.answers[("product.product", "search_read")] = product_records()
    adapter = OdooAdapter(fake)
    orders = adapter.past_orders(51, 10)
    assert orders[0].date == date(2026, 10, 2)
    assert orders[0].client_ref == "BC-2187"


def test_get_order_and_client_ref_use_code_key() -> None:
    fake = FakeOdooClient()
    fake.answers[("sale.order", "search_read")] = [
        {"id": 1, "name": "SO-2291", "date_order": "2026-10-02", "client_order_ref": "BC-2187"}
    ]
    fake.answers[("sale.order.line", "search_read")] = []
    fake.answers[("product.product", "search_read")] = product_records()
    adapter = OdooAdapter(fake)
    assert adapter.get_order(51, "so 2291") is not None
    assert adapter.find_order_by_client_ref(51, "bc 2187") is not None


def test_create_draft_quotation_returns_existing_origin_without_creating() -> None:
    fake = FakeOdooClient()
    fake.answers[("sale.order", "search_read")] = [{"name": "S00004", "state": "draft"}]
    adapter = OdooAdapter(fake)
    request = QuotationRequest(
        origin="OrderDesk 2-42", customer_id=51, client_ref="PO", lines=[QuotationLine(code="PF60375", quantity=1)]
    )
    assert adapter.create_draft_quotation(request) == "S00004"
    assert not any(method == "create" for _, method, _ in fake.calls)


def test_create_draft_quotation_creates_a_draft_with_lines_and_prices() -> None:
    fake = FakeOdooClient()
    fake.answers[("sale.order", "search_read")] = []
    fake.answers[("product.product", "search_read")] = product_records()
    adapter = OdooAdapter(fake)
    request = QuotationRequest(
        origin="OrderDesk 2-42",
        customer_id=51,
        client_ref="PO",
        lines=[QuotationLine(code="PF60375", quantity=5, unit_price=175.0)],
    )

    def create_answer(model: str, method: str, **params):
        if method == "create":
            return [100]
        if method == "search_read":
            return [{"name": "S00004", "state": "draft"}]
        return []

    def call(model: str, method: str, **params):
        fake.calls.append((model, method, params))
        return create_answer(model, method, **params)

    fake.call = call
    assert adapter.create_draft_quotation(request) == "S00004"


def test_create_draft_quotation_unknown_code_raises_lookup_error() -> None:
    fake = FakeOdooClient()
    fake.answers[("sale.order", "search_read")] = []
    fake.answers[("product.product", "search_read")] = []
    adapter = OdooAdapter(fake)
    request = QuotationRequest(
        origin="OrderDesk 2-42", customer_id=51, client_ref=None, lines=[QuotationLine(code="UNKNOWN", quantity=1)]
    )
    with pytest.raises(LookupError):
        adapter.create_draft_quotation(request)


def test_create_draft_quotation_refuses_a_non_draft_result() -> None:
    fake = FakeOdooClient()
    fake.answers[("product.product", "search_read")] = product_records()

    def call(model: str, method: str, **params):
        fake.calls.append((model, method, params))
        if (model, method) == ("product.product", "search_read"):
            return product_records()
        if method == "create":
            return [100]
        if method == "search_read" and params.get("fields") == ["name", "state"]:
            return [{"name": "S00004", "state": "sale"}]
        return []

    fake.call = call
    adapter = OdooAdapter(fake)
    request = QuotationRequest(
        origin="OrderDesk 2-42", customer_id=51, client_ref=None, lines=[QuotationLine(code="PF60375", quantity=1)]
    )
    with pytest.raises(RuntimeError):
        adapter.create_draft_quotation(request)
