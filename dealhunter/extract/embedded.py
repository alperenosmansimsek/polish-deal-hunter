"""Extract products from JSON state embedded in pages (Next.js, Nuxt, Redux, Apollo...)."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin

from ..models import Product
from ..prices import to_price
from ..text import clean

NAME_KEYS = ("name", "title", "productName", "product_name", "displayName", "nazwa", "fullName")
PRICE_KEYS = ("price", "finalPrice", "final_price", "salePrice", "sale_price", "currentPrice", "current_price",
              "priceValue", "promoPrice", "promotionalPrice", "special_price", "specialPrice", "gross", "priceGross",
              "price_gross", "sellingPrice", "actualPrice", "minPrice", "lowestPrice", "cena")
OLD_KEYS = ("oldPrice", "old_price", "regularPrice", "regular_price", "originalPrice", "original_price",
            "listPrice", "list_price", "basePrice", "base_price", "priceBefore", "previousPrice", "catalogPrice",
            "strikePrice", "strikethroughPrice", "crossedPrice", "msrp", "recommendedRetailPrice", "rrp")
URL_KEYS = ("url", "href", "link", "productUrl", "product_url", "canonicalUrl", "uri", "path", "permalink",
            "slug", "urlKey", "url_key", "seoUrl", "shareUrl")
BRAND_KEYS = ("brand", "brandName", "brand_name", "manufacturer", "producer", "marka", "designer")
IMG_KEYS = ("image", "imageUrl", "image_url", "img", "thumbnail", "photo", "mainImage", "picture", "images", "photos", "media")

_ASSIGN_RE = re.compile(r"(?:window\.|self\.)?[A-Za-z_$][\w$.]*\s*=\s*(\{.*\})\s*;?\s*$", re.S)

MAX_NODES = 400_000


def _json_blobs(tree):
    for s in tree.css("script"):
        typ = (s.attributes.get("type") or "").lower()
        if "ld+json" in typ:
            continue
        raw = (s.text() or "").strip()
        if len(raw) < 200:
            continue
        if typ in ("application/json", "application/x-json") or raw[:1] in "{[":
            try:
                yield json.loads(raw)
                continue
            except Exception:
                pass
        m = _ASSIGN_RE.search(raw[:2_000_000])
        if m:
            try:
                yield json.loads(m.group(1))
            except Exception:
                continue


def _get(d: dict, keys):
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    return None


def _str_url(v):
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return _str_url(_get(v, ("url", "href", "path", "src")))
    return None


def _img(v):
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        return _img(_get(v, ("url", "src", "href", "large", "medium", "original", "path")))
    return None


def _as_product(d: dict, base_url: str, url_prefix_hint: str) -> Product | None:
    name = _get(d, NAME_KEYS)
    if not isinstance(name, str) or not (3 <= len(name) <= 250):
        return None
    price_raw = _get(d, PRICE_KEYS)
    price = to_price(price_raw)
    if price is None:
        return None
    url = _str_url(_get(d, URL_KEYS))
    if not url or len(url) < 2 or " " in url.strip():
        return None
    if not url.startswith(("http", "/")):
        url = url_prefix_hint + url
    old = to_price(_get(d, OLD_KEYS))
    if old is None and isinstance(price_raw, dict):
        old = to_price(_get(price_raw, OLD_KEYS))
    brand = _get(d, BRAND_KEYS)
    if isinstance(brand, dict):
        brand = _get(brand, ("name", "title", "label"))
    if not isinstance(brand, str):
        brand = None
    img = _img(_get(d, IMG_KEYS))
    ctx_bits = [name, brand or ""]
    for k in ("color", "colour", "kolor", "gender", "plec", "category", "categoryName", "subtitle", "description"):
        v = d.get(k)
        if isinstance(v, str) and len(v) < 120:
            ctx_bits.append(v)
        elif isinstance(v, dict):
            v2 = _get(v, ("name", "title", "label"))
            if isinstance(v2, str):
                ctx_bits.append(v2)
    sizes = None
    for k in ("sizes", "availableSizes", "available_sizes", "rozmiary", "size"):
        v = d.get(k)
        if isinstance(v, list) and v and len(v) < 60:
            vals = []
            for s in v:
                if isinstance(s, (str, int, float)):
                    vals.append(str(s))
                elif isinstance(s, dict):
                    lab = _get(s, ("label", "name", "value", "size", "title"))
                    av = s.get("available", s.get("isAvailable", s.get("inStock", True)))
                    if lab is not None and av not in (False, 0, "false"):
                        vals.append(str(lab))
            if vals:
                sizes = vals
                break
    return Product(
        url=urljoin(base_url, url), title=clean(name), price=price, old_price=old if old and old > price else None,
        brand=clean(brand) or None, image=urljoin(base_url, img) if img else None,
        context=clean(" ".join(ctx_bits))[:600], source="embedded", sizes=sizes,
    )


def extract_embedded(tree, base_url: str) -> list[Product]:
    best: list[Product] = []
    for blob in _json_blobs(tree):
        found: list[Product] = []
        seen = set()
        stack = [blob]
        n = 0
        while stack and n < MAX_NODES:
            cur = stack.pop()
            n += 1
            if isinstance(cur, dict):
                p = _as_product(cur, base_url, "/")
                if p and p.url not in seen:
                    seen.add(p.url)
                    found.append(p)
                stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
            elif isinstance(cur, list):
                stack.extend(v for v in cur if isinstance(v, (dict, list)))
        if len(found) > len(best):
            best = found
    # stack-based traversal reverses order; restore approximate page order
    best.reverse()
    return best if len(best) >= 3 else []
