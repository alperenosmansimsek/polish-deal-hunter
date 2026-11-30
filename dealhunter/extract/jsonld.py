"""schema.org JSON-LD product extraction."""
from __future__ import annotations

import json
from urllib.parse import urljoin

from ..models import Product
from ..prices import to_price
from ..text import clean


def iter_ld(tree):
    for s in tree.css('script[type="application/ld+json"]'):
        raw = s.text() or ""
        try:
            data = json.loads(raw)
        except Exception:
            try:
                data = json.loads(raw.replace("\n", " ").replace("\t", " "))
            except Exception:
                continue
        yield from _flatten(data)


def _flatten(d):
    if isinstance(d, list):
        for i in d:
            yield from _flatten(i)
    elif isinstance(d, dict):
        if "@graph" in d:
            yield from _flatten(d["@graph"])
        yield d


def _types(d) -> set[str]:
    t = d.get("@type")
    if isinstance(t, list):
        return {str(x) for x in t}
    return {str(t)} if t else set()


def _first(v):
    if isinstance(v, list):
        return v[0] if v else None
    return v


def product_from_ld(d: dict, base_url: str) -> Product | None:
    name = clean(d.get("name"))
    url = d.get("url") or d.get("@id") or ""
    if isinstance(url, dict):
        url = url.get("@id", "")
    offers = d.get("offers")
    price = old = None
    currency = "PLN"
    sizes: list[str] = []
    offer_list = offers if isinstance(offers, list) else ([offers] if offers else [])
    for o in offer_list:
        if not isinstance(o, dict):
            continue
        if "AggregateOffer" in _types(o):
            price = price or to_price(o.get("lowPrice") or o.get("price"))
            inner = o.get("offers")
            if isinstance(inner, list):
                offer_list.extend(x for x in inner if isinstance(x, dict))
            continue
        spec = o.get("priceSpecification")
        if isinstance(spec, list):
            spec = spec[0] if spec else None
        p = to_price(o.get("price")) or (to_price(spec.get("price")) if isinstance(spec, dict) else None)
        if p and (price is None or p < price):
            price = p
        currency = o.get("priceCurrency") or currency
        if not url and o.get("url"):
            url = o["url"]
    if not name or not url:
        return None
    brand = d.get("brand")
    if isinstance(brand, list):
        brand = _first(brand)
    if isinstance(brand, dict):
        brand = brand.get("name")
    image = _first(d.get("image"))
    if isinstance(image, dict):
        image = image.get("url") or image.get("contentUrl")
    color = d.get("color") if isinstance(d.get("color"), str) else None
    return Product(
        url=urljoin(base_url, str(url)), title=name, price=price, old_price=old,
        currency=str(currency or "PLN").upper(), brand=clean(brand) or None,
        image=urljoin(base_url, image) if isinstance(image, str) else None,
        context=clean(" ".join(filter(None, [name, str(brand or ""), str(d.get("category") or ""), color or ""]))),
        source="jsonld", sizes=sizes or None, color=color,
    )


def extract_jsonld(tree, base_url: str) -> list[Product]:
    out: list[Product] = []
    for d in iter_ld(tree):
        types = _types(d)
        if types & {"ItemList", "OfferCatalog", "SearchResultsPage", "CollectionPage"}:
            items = d.get("itemListElement")
            if not items and isinstance(d.get("mainEntity"), dict):
                items = d["mainEntity"].get("itemListElement")
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                inner = it.get("item") if isinstance(it.get("item"), dict) else it
                if _types(inner) & {"Product", "IndividualProduct", "ProductGroup"} or inner.get("offers"):
                    p = product_from_ld(inner, base_url)
                    if p:
                        out.append(p)
        elif types & {"Product", "IndividualProduct", "ProductGroup"}:
            p = product_from_ld(d, base_url)
            if p:
                out.append(p)
    return out


def product_page_sizes(tree) -> tuple[list[str], list[str]] | None:
    """From a product page's JSON-LD return (available_sizes, all_sizes) if variants are described."""
    avail, allsz = [], []
    for d in iter_ld(tree):
        types = _types(d)
        variants = []
        if "ProductGroup" in types:
            variants = d.get("hasVariant") or []
        elif "Product" in types:
            offers = d.get("offers")
            offers = offers if isinstance(offers, list) else [offers]
            for o in offers:
                if isinstance(o, dict) and (o.get("size") or o.get("name")):
                    variants.append({"size": o.get("size") or o.get("name"), "offers": o})
            if d.get("size") and not variants:
                variants = [d]
        for v in variants:
            if not isinstance(v, dict):
                continue
            size = v.get("size")
            if isinstance(size, dict):
                size = size.get("name")
            if not size:
                continue
            size = clean(str(size))
            allsz.append(size)
            o = v.get("offers")
            o = _first(o) if isinstance(o, list) else o
            availability = str((o or {}).get("availability", "")) if isinstance(o, dict) else ""
            if not availability or "InStock" in availability or "LimitedAvailability" in availability or "PreOrder" in availability:
                avail.append(size)
    if allsz:
        return avail, allsz
    return None
