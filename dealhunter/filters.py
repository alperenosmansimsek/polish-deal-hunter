"""Decide whether a scraped product fits a subscription."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import unquote

from .models import Product, Subscription
from .normalize import (brand_matches, color_matches, detect_sizes_in_text, gender_matches, keyword_matches,
                        resolve_keyword, sizes_in_text, sizes_match)
from .text import fold


@dataclass
class Verdict:
    ok: bool
    reason: str = ""
    size_unknown: bool = False   # passes, but sizes need a product-page check


def haystack(p: Product) -> str:
    return fold(" ".join([p.title or "", p.brand or "", unquote(p.url or "").replace("-", " ").replace("_", " "),
                          p.context or "", p.color or ""]))


def check(p: Product, sub: Subscription, spec: dict | None = None) -> Verdict:
    spec = spec or resolve_keyword(sub.keyword)
    title_hay = fold(" ".join([p.title or "", unquote(p.url or "").replace("-", " ")]))
    hay = haystack(p)

    if p.price is None:
        return Verdict(False, "no price")
    if p.currency and p.currency.upper() not in ("PLN", "ZŁ", "ZL"):
        return Verdict(False, f"currency {p.currency}")
    if sub.price_max is not None and p.price > sub.price_max:
        return Verdict(False, "too expensive")
    if sub.price_min is not None and p.price < sub.price_min:
        return Verdict(False, "too cheap")
    # relevance: the product type must appear in title/url (card context is too noisy for this)
    if not keyword_matches(spec, title_hay):
        return Verdict(False, "not relevant")
    if not brand_matches(sub.brands, p.brand, fold((p.title or "") + " " + (p.brand or "") + " " + (p.context or "")[:300] + " " + unquote(p.url or "").replace("-", " "))):
        return Verdict(False, "brand")
    if not gender_matches(sub.genders, hay):
        return Verdict(False, "gender")
    if not color_matches(sub.colors, fold((p.title or "") + " " + unquote(p.url or "").replace("-", " ")), p.color):
        return Verdict(False, "color")

    if sub.sizes:
        sizes = p.sizes or detect_sizes_in_text(fold(p.title or ""))
        m = sizes_match(sub.sizes, sizes)
        if m is False:
            return Verdict(False, "size")
        if m is None:
            if sizes_in_text(sub.sizes, hay):
                return Verdict(True)
            return Verdict(True, size_unknown=True)
    return Verdict(True)
