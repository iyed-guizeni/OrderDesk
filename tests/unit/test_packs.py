import pytest

from orderdesk.catalogue.text import code_key
from orderdesk.profiles.demo_catalogue import DEMO_PRODUCTS
from orderdesk.profiles.ondyna import ONDYNA_PROFILE
from orderdesk.profiles.packs import get_pack, make_pack_catalogue


def test_get_pack_unknown_raises() -> None:
    with pytest.raises(ValueError, match="unknown business pack"):
        get_pack("unknown")


def test_rivalia_pack_is_consistent() -> None:
    pack = get_pack("rivalia")
    assert len(pack.products) == 16
    codes = [code_key(product.code) for product in pack.products]
    assert len(codes) == len(set(codes))
    by_code = {product.code: product for product in pack.products}
    for _customer_id, orders in pack.past_orders.items():
        for order in orders:
            for line in order.lines:
                assert line.code in by_code
    customer_addresses = set(pack.customers)
    for sample in pack.samples:
        assert sample.sender in customer_addresses
    assert all(product.list_price is not None and product.list_price > 0 for product in pack.products)


def test_rivalia_pack_uses_no_real_brand() -> None:
    pack = get_pack("rivalia")
    forbidden = ("ondyna", "cristina", "profilo")
    rendered = (
        f"{pack.profile.lower()} "
        f"{' '.join(p.name.lower() for p in pack.products)} "
        f"{' '.join(s.body.lower() for s in pack.samples)}"
    )
    assert not any(word in rendered for word in forbidden)
    demo_codes = {code_key(product.code) for product in DEMO_PRODUCTS}
    assert not any(code_key(product.code) in demo_codes for product in pack.products)


def test_ondyna_pack_keeps_the_current_demo_data() -> None:
    pack = get_pack("ondyna")
    assert pack.products is DEMO_PRODUCTS
    assert pack.profile == ONDYNA_PROFILE


def test_rivalia_fr_order_lines_resolve_on_the_catalogue() -> None:
    catalogue = make_pack_catalogue(get_pack("rivalia"))
    first = catalogue.search("mitigeurs lavabo Arvea noir mat", 5)[0]
    assert first.product.code == "FA21011"
    assert first.score == 1.0
    second = catalogue.search("colonnes de douche thermostatiques Velona chrome", 5)[0]
    assert second.product.code == "FV31010"
    assert second.score == 1.0
