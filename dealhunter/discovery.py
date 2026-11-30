"""Find a shop's search URL automatically (so 200+ shops need no hand-written config)."""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import urlencode, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser

from .extract import extract_products
from .fetcher import Page, looks_js_shell
from .normalize import keyword_matches, resolve_keyword
from .sites import Site, fill_template

log = logging.getLogger(__name__)

SEARCH_PARAM_NAMES = ["q", "query", "search", "s", "phrase", "text", "search_text", "string", "Ntt", "k", "keyword",
                      "keywords", "fraza", "szukaj", "searchTerm", "term", "search_query", "w", "qs", "filter[search]",
                      "query[querystring]", "search-text", "searchQuery", "searchtext"]

COMMON_PATTERNS = [
    "search?q={q}", "szukaj?q={q}", "wyszukiwanie?q={q}", "search?query={q}", "szukaj?query={q}", "s?q={q}",
    "catalogsearch/result/?q={q}", "search?text={q}", "szukaj?phrase={q}", "wyszukiwarka?q={q}", "search.php?text={q}",
    "pl/searchquery/{q_raw}", "searchquery/{q_raw}", "?s={q}&post_type=product", "szukaj?controller=search&s={q}",
    "search/{q_raw}", "szukaj/{q_raw}", "search?search={q}", "szukaj.html?text={q}", "products?search={q}",
    "wyszukaj?q={q}", "search?term={q}", "search?searchTerm={q}", "szukaj,{q_raw}", "s/{q_raw}",
]

PROBE_TERMS = {"sport": "kurtka", "fashion": "kurtka", "marketplace": "kurtka", "electronics": "laptop",
               "home": "lampa", "beauty": "krem", "books_hobby": "gra", "kids": "klocki", "grocery": "kawa"}


def probe_term(site: Site) -> str:
    for c in site.cats:
        if c in PROBE_TERMS:
            return PROBE_TERMS[c]
    return "kurtka"


def _candidates_from_home(page: Page, base_url: str) -> list[str]:
    out: list[str] = []
    tree = LexborHTMLParser(page.html)
    # 1) schema.org SearchAction
    for s in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(s.text() or "")
        except Exception:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                pa = d.get("potentialAction")
                acts = pa if isinstance(pa, list) else [pa] if pa else []
                for a in acts:
                    if not isinstance(a, dict):
                        continue
                    target = a.get("target")
                    if isinstance(target, dict):
                        target = target.get("urlTemplate")
                    if isinstance(target, list):
                        target = target[0] if target else None
                    if isinstance(target, str) and "{" in target:
                        out.append(re.sub(r"(?<!:)//+", "/", re.sub(r"\{[^}]+\}", "{q}", target)))
                stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
    # 2) HTML search forms
    for form in tree.css("form"):
        method = (form.attributes.get("method") or "get").lower()
        if method != "get":
            continue
        inputs = form.css("input")
        field = None
        for inp in inputs:
            a = inp.attributes
            name = a.get("name") or ""
            typ = (a.get("type") or "text").lower()
            if not name:
                continue
            if typ == "search" or name in SEARCH_PARAM_NAMES or re.search(r"search|szuk|query|fraz", name, re.I):
                if typ in ("text", "search", ""):
                    field = name
                    break
        if not field:
            continue
        action = form.attributes.get("action") or page.url
        action = urljoin(page.url, action)
        params = {}
        for inp in inputs:
            a = inp.attributes
            if (a.get("type") or "").lower() == "hidden" and a.get("name") and a.get("value") is not None:
                if len(params) < 4:
                    params[a["name"]] = a["value"]
        qs = urlencode(params)
        sep = "&" if "?" in action else "?"
        out.append(f"{action}{sep}{qs + '&' if qs else ''}{field}={{q}}")
    # 3) common patterns on the shop's base path and on the host root
    root = f"{urlparse(page.url).scheme}://{urlparse(page.url).netloc}/"
    bases = [base_url] if base_url.rstrip("/") == root.rstrip("/") else [base_url, root]
    for b in bases:
        for pat in COMMON_PATTERNS:
            out.append(urljoin(b, pat))
    # dedupe, keep order
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def validate(page: Page, term: str) -> int:
    """Score a search result page: number of relevant products (0 = not a working search)."""
    if not page.ok:
        return 0
    products = extract_products(page.html, page.url)
    if len(products) < 3:
        return 0
    spec = resolve_keyword(term)
    from .text import fold
    relevant = sum(1 for p in products if keyword_matches(spec, fold(p.title + " " + p.url.replace("-", " "))))
    return relevant if relevant >= 1 else 0


def discover(site: Site, fetch, max_candidates: int = 14, use_browser: bool = True) -> tuple[str | None, str | None, str]:
    """fetch(url, prefer_mode) -> Page. Returns (template, mode, note)."""
    home = fetch(site.base_url, None)
    if not home.ok:
        return None, None, f"homepage failed: status={home.status} blocked={home.blocked} {home.error or ''}".strip()
    term = probe_term(site)
    tried = 0
    browser_budget = 1
    for tpl in _candidates_from_home(home, site.base_url):
        if tried >= max_candidates:
            break
        tried += 1
        url = fill_template(tpl, term)
        page = fetch(url, None)
        score = validate(page, term)
        # client-side rendered search page: the first few (most likely) candidates get a browser retry
        if not score and page.ok and page.mode == "http" and (looks_js_shell(page.html) or (tried == 1 and browser_budget > 0)) and use_browser:
            browser_budget -= 1
            page = fetch(url, "browser")
            score = validate(page, term)
        log.debug("discover %s %s -> %s", site.domain, url, score)
        if score:
            return tpl, page.mode, f"ok ({score} relevant for '{term}')"
    return None, home.mode, f"no working search found ({tried} tried)"
