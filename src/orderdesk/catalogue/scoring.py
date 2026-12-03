from collections.abc import Iterable

from orderdesk.catalogue.text import tokens
from orderdesk.domain.catalogue import Candidate, Product


def product_tokens(product: Product) -> set[str]:
    return tokens(f"{product.code} {product.name} {product.finish or ''}")


def rank_products(products: Iterable[Product], text: str, limit: int) -> list[Candidate]:
    """Score = share of the client's words found in the product; best first, then code."""
    wanted = tokens(text)
    if not wanted:
        return []
    scored = []
    for product in products:
        hits = len(wanted & product_tokens(product))
        if hits:
            scored.append(Candidate(product=product, score=round(hits / len(wanted), 3)))
    return sorted(scored, key=lambda c: (-c.score, c.product.code))[:limit]
