from orderdesk.catalogue.scoring import rank_products
from orderdesk.profiles.demo_catalogue import make_demo_catalogue


def test_rank_products_matches_the_old_memory_search() -> None:
    catalogue = make_demo_catalogue()
    results = catalogue.search("mitigeur lavabo profilo noir mat", 5)
    assert [(item.product.code, item.score) for item in results] == [
        ("PF60377", 1.0),
        ("PF60376", 0.8),
        ("PF60381", 0.8),
        ("PF60375", 0.6),
        ("PF60378", 0.6),
    ]


def test_rank_products_empty_text_and_limit() -> None:
    catalogue = make_demo_catalogue()
    assert rank_products(catalogue._products.values(), "", 5) == []
    results = rank_products(catalogue._products.values(), "mitigeur", 2)
    assert len(results) == 2
