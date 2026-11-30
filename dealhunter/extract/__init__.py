"""Combine all extraction strategies into one product list for a listing page."""
from __future__ import annotations

from urllib.parse import urlparse

from selectolax.lexbor import LexborHTMLParser

from ..models import Product
from .cards import extract_cards, html_page_sizes
from .embedded import extract_embedded
from .jsonld import extract_jsonld, product_page_sizes


def _canon(url: str) -> str:
    u = urlparse(url)
    return f"{u.netloc.lower().removeprefix('www.')}{u.path.rstrip('/')}"


def extract_products(html: str, base_url: str) -> list[Product]:
    results: list[list[Product]] = []
    for fn in (extract_jsonld, extract_embedded, extract_cards):
        try:
            tree = LexborHTMLParser(html)   # cards mutates the tree, so parse per strategy
            results.append(fn(tree, base_url))
        except Exception:
            results.append([])
    results.sort(key=len, reverse=True)
    primary = results[0]
    merged: dict[str, Product] = {}
    for p in primary:
        merged.setdefault(_canon(p.url), p)
    for other in results[1:]:
        for p in other:
            k = _canon(p.url)
            if k in merged:
                m = merged[k]
                m.brand = m.brand or p.brand
                m.old_price = m.old_price or (p.old_price if p.old_price and m.price and p.old_price > m.price else None)
                m.image = m.image or p.image
                m.sizes = m.sizes or p.sizes
                if p.context and p.context not in m.context:
                    m.context = (m.context + " | " + p.context)[:1500]
            elif len(other) >= 3:
                merged[k] = p
    return list(merged.values())


def extract_sizes(html: str) -> tuple[list[str], list[str]] | None:
    """Return (available, all) sizes from a product page, or None if unknown."""
    tree = LexborHTMLParser(html)
    r = product_page_sizes(tree)
    if r and r[1]:
        return r
    return html_page_sizes(LexborHTMLParser(html))


__all__ = ["extract_products", "extract_sizes"]
