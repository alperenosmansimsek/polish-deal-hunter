"""Generic product-card extraction from rendered HTML.

Works on any shop listing page without site-specific selectors:
  1. find every element whose own text is a price ("49 zł", "1 299,99 zł")
  2. for each price, walk up to the smallest ancestor that also contains a product link
  3. that ancestor is a "card": take link, title, image, prices, brand-ish text from it
  4. keep the dominant card shapes (removes banners, recommendations widgets, etc.)
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from urllib.parse import urljoin, urlparse

from ..models import Product
from ..prices import INSTALLMENT_RE, OMNIBUS_RE, PRICE_RE, SAVINGS_RE, SHIPPING_RE, find_prices
from ..text import clean

OLD_CLASS_RE = re.compile(r"old-?price|price-?old|\bold\b|regular|before|strike|crossed|previous|przekre|base-?price|price--?standard|line-through|price-?was|was-?price", re.I)
OMNIBUS_CLASS_RE = re.compile(r"omnibus|lowest|najnizsz|30", re.I)
BAD_LINK_RE = re.compile(
    r"/(koszyk|cart|basket|login|logowanie|konto|account|rejestracja|register|wishlist|ulubione|schowek|"
    r"pomoc|help|kontakt|contact|regulamin|blog|poradnik|sklepy|stores|newsletter|faq|checkout)(/|$|\?)"
    r"|^(mailto|tel|javascript):|#$",
    re.I,
)
TITLE_JUNK_RE = re.compile(r"^(ocena\b.*|.*gwiazdek.*|.*recenzj.*|sponsorowan.*|reklama|do koszyka|dodaj do koszyka|kup teraz|zobacz|sprawdź|więcej|nowość|bestseller|promocja|-?\d+\s*%|\d+[,.]?\d*\s*zł)$", re.I)

# price labels that sit in [class*=price-title] etc.: "Cena", "Cena początkowa", "Najniższa cena"
PRICE_LABEL_RE = re.compile(r"^(cena|price|najni[zż]sza cena|regularna cena|cena regularna|cena pocz[aą]tkowa|"
                            r"cena katalogowa|cena promocyjna|od|from)\b[\s:]*(\S+\s*){0,4}$", re.I)
# trailing noise glued to names: "... opinie (139) 99", "... (25 ocen)", "... Ostatnie sztuki"
TITLE_TAIL_RE = re.compile(r"\s+(opinie\s*\(\d+\)|\(\d+\s*(ocen|ocena|opinii|opinie|recenzji)?\)\s*$|ostatnie sztuki\b).*$", re.I)

MAX_CARD_TEXT = 900
MAX_UP = 15


def _own_text(node) -> str:
    return clean(node.text(deep=False) or "")


def _is_price_leaf(node) -> bool:
    txt = node.text(deep=True) or ""
    if len(txt) > 400:
        return False
    txt = clean(txt)
    if len(txt) > 60:
        return False
    return PRICE_RE.search(txt) is not None


def _attrs(node) -> str:
    a = node.attributes or {}
    return " ".join(str(a.get(k) or "") for k in ("class", "data-testid", "data-test", "id", "itemprop", "aria-label"))


def _price_kind(node) -> str:
    """current | old | omnibus | ignore — inspect the node and a few ancestors."""
    own = clean(node.text(deep=True) or "")
    if re.match(r"^[-−–]\s*\d", own):
        return "ignore"
    cur = node
    for _ in range(2):
        if cur is None:
            break
        tag = (cur.tag or "").lower()
        if tag in ("del", "s", "strike"):
            return "old"
        attrs = _attrs(cur)
        style = (cur.attributes or {}).get("style") or ""
        if "line-through" in style:
            return "old"
        if OMNIBUS_CLASS_RE.search(attrs) and "price" in attrs.lower():
            return "omnibus"
        if OLD_CLASS_RE.search(attrs):
            return "old"
        cur = cur.parent
    # look at surrounding text (parent) for omnibus / installments / shipping wording
    label = _label(node)
    if re.search(r"bez kodu|regularna|katalogow|poprzednia|przed obni|sugerowana|cena pierwotna|was\b", label, re.I):
        return "old"
    if OMNIBUS_RE.search(label):
        return "omnibus"
    if SAVINGS_RE.search(label) or INSTALLMENT_RE.search(label) or SHIPPING_RE.search(label):
        return "ignore"
    if INSTALLMENT_RE.search(_after(node)):
        return "ignore"
    return "current"


def _label(node) -> str:
    """Words that describe this price: its own non-numeric text plus the text right before it."""
    own = clean(node.text(deep=True) or "")
    label = PRICE_RE.sub(" ", own)
    parent = node.parent
    if parent is not None:
        ptxt = clean(parent.text(deep=True) or "")
        idx = ptxt.find(own)
        if idx > 0:
            before = ptxt[max(0, idx - 70):idx]
            # only keep what comes after the previous price in that window
            parts = PRICE_RE.split(before)
            label = (parts[-1] if parts else before) + " " + label
    return clean(label)


def _after(node) -> str:
    """Text right after this price ('219,98 zł × 5 rat 0%' -> '× 5 rat 0%'), up to the next price."""
    own = clean(node.text(deep=True) or "")
    cur = node
    for _ in range(2):
        parent = cur.parent
        if parent is None:
            break
        ptxt = clean(parent.text(deep=True) or "")
        idx = ptxt.find(own)
        if idx >= 0 and len(ptxt) > idx + len(own):
            tail = ptxt[idx + len(own): idx + len(own) + 30]
            return PRICE_RE.split(tail)[0]
        cur = parent
    return ""


def _good_href(href: str, base_host: str) -> bool:
    if not href or BAD_LINK_RE.search(href):
        return False
    if href.startswith("http"):
        host = urlparse(href).netloc.lower()
        b = base_host.lower()
        root = ".".join(b.split(".")[-2:])
        if root not in host:
            return False
    path = urlparse(href).path
    return len(path) > 1


def _card_links(node, base_host: str) -> list:
    return [a for a in node.css("a[href]") if _good_href(a.attributes.get("href") or "", base_host)]


def _signature(node) -> str:
    cls = (node.attributes or {}).get("class") or ""
    cls = " ".join(sorted(c for c in cls.split() if not re.search(r"\d{2,}", c))[:4])
    return f"{node.tag}.{cls}"


def _strip_prices(t: str) -> str:
    """'Kurtka X, Rozmiar: S, 21.00 zł, 24.95 zł' -> 'Kurtka X, Rozmiar: S'"""
    m = PRICE_RE.search(t)
    if m:
        t = t[: m.start()]
    t = TITLE_TAIL_RE.sub("", t.strip(" ,·|-–:"))
    return t.strip(" ,·|-–:")


def _pick_title(card, link_nodes) -> str:
    cands: list[tuple[int, str]] = []   # (tier, text): lower tier = more trustworthy
    for sel in ("[itemprop=name]", "h1", "h2", "h3", "h4", "[class*=title]", "[class*=name]", "[class*=Title]",
                "[class*=Name]", "[data-testid*=title]", "[data-testid*=name]"):
        for n in card.css(sel):
            cands.append((1, n.text(separator=" ")))
    for a in link_nodes:
        for key in ("title", "aria-label"):
            cands.append((2, a.attributes.get(key) or ""))
        cands.append((3, a.text(separator=" ")))
    for n in card.css("[title]"):
        cands.append((2, n.attributes.get("title") or ""))
    for img in card.css("img[alt]"):
        cands.append((4, img.attributes.get("alt") or ""))

    best, best_score = "", -1.0
    for tier, raw in cands:
        c = _strip_prices(clean(raw))
        if not (3 <= len(c) <= 220) or TITLE_JUNK_RE.match(c) or PRICE_LABEL_RE.match(c) or not re.search(r"[A-Za-zÀ-ž]{2}", c):
            continue
        score = (4 - tier) * 25 + min(len(c), 80) * 0.6 + min(c.count(" "), 10)
        if tier == 4 and len(c) > 90:
            score -= 30   # long alt texts are usually image descriptions
        if score > best_score:
            best, best_score = c, score
    return best


def _pick_image(card, base_url: str) -> str | None:
    for img in card.css("img"):
        a = img.attributes or {}
        for k in ("src", "data-src", "data-original", "data-lazy", "data-srcset", "srcset"):
            v = a.get(k)
            if v and not v.startswith("data:"):
                v = v.split(",")[0].strip().split(" ")[0]
                return urljoin(base_url, v)
    for s in card.css("source[srcset]"):
        v = (s.attributes.get("srcset") or "").split(",")[0].strip().split(" ")[0]
        if v:
            return urljoin(base_url, v)
    return None


_CUR_HINT = re.compile(r"z[lł]|pln", re.I)


def _node_key(n):
    return n.mem_id if hasattr(n, "mem_id") else id(n)


def _glued_digits_before(el) -> bool:
    """True if the siblings right before `el` are only digits/separators ('<strong>506</strong><span>,</span>')."""
    sib, found = el.prev, False
    while sib is not None:
        t = (sib.text(deep=True) if sib.tag != "-text" else sib.text_content) or ""
        t = t.replace("\u00a0", " ").replace("\u202f", " ")
        if not t.strip():
            sib = sib.prev
            continue
        if not re.fullmatch(r"[\d\s,.]+", t):
            break
        found = found or bool(re.search(r"\d", t))
        sib = sib.prev
    return found


def _whole_price(el):
    """'<strong>506</strong><span>,</span><span>98 zł</span>': the span alone looks like '98 zł'.
    Climb while the parent glues more digits in front of it (but not a title ending in a number)."""
    for _ in range(3):
        p = el.parent
        if p is None or not _is_price_leaf(p) or not _glued_digits_before(el):
            break
        el = p
    return el


def _price_nodes(root) -> list:
    """Smallest elements whose text is a price. Starts from text nodes mentioning the currency
    (cheap) and climbs until the element text forms a full price (handles '24<!-- -->,90 zł')."""
    out, seen = [], set()
    for tn in root.traverse(include_text=True):
        if tn.tag != "-text":
            continue
        t = tn.text_content or ""
        if not _CUR_HINT.search(t) and not re.search(r"\d", t):
            continue
        if not _CUR_HINT.search(t):
            continue
        el = tn.parent
        for _ in range(3):
            if el is None:
                break
            if _is_price_leaf(el):
                el = _whole_price(el)
                k = _node_key(el)
                if k not in seen:
                    seen.add(k)
                    out.append(el)
                break
            el = el.parent
    return out


def extract_cards(tree, base_url: str) -> list[Product]:
    base_host = urlparse(base_url).netloc
    body = tree.body
    if body is None:
        return []
    for bad in body.css("script, style, noscript, svg, template, iframe"):
        bad.decompose()

    price_nodes = _price_nodes(body)

    # mark every element that contains a price node
    has_price: set = set()
    for pn in price_nodes:
        cur = pn
        while cur is not None and cur.tag not in ("html",):
            k = _node_key(cur)
            if k in has_price:
                break
            has_price.add(k)
            cur = cur.parent

    link_cache: dict = {}

    def has_link(n) -> bool:
        k = _node_key(n)
        if k not in link_cache:
            link_cache[k] = (n.tag == "a" and _good_href(n.attributes.get("href") or "", base_host)) or bool(_card_links(n, base_host))
        return link_cache[k]

    repeat_cache: dict = {}

    def repeating_children(parent) -> int:
        """How many children of `parent` contain both a price and a product link."""
        k = _node_key(parent)
        if k not in repeat_cache:
            cnt = 0
            for ch in parent.iter():
                if _node_key(ch) in has_price and has_link(ch):
                    cnt += 1
                    if cnt >= 3:
                        break
            repeat_cache[k] = cnt
        return repeat_cache[k]

    cards: dict[int, tuple] = {}
    unassigned = []
    for pn in price_nodes:
        cur = pn
        card = None
        for _ in range(30):
            parent = cur.parent
            if parent is None or parent.tag in ("html",):
                break
            if has_link(cur) and repeating_children(parent) >= 3:
                card = cur
                break
            cur = parent
        if card is not None:
            text_len = len(clean(card.text(deep=True) or ""))
            if text_len <= MAX_CARD_TEXT * 2:
                links = ([card] if card.tag == "a" else []) + _card_links(card, base_host)
                links = [a for a in links if _good_href(a.attributes.get("href") or "", base_host)]
                if links:
                    hrefs = {urljoin(base_url, a.attributes.get("href")).split("#")[0] for a in links}
                    cards.setdefault(_node_key(card), (card, links, hrefs))
                    continue
        unassigned.append(pn)

    # fallback for prices that are not part of a repeating list: smallest linked ancestor
    for pn in unassigned:
        cur = pn
        found = None
        for _ in range(MAX_UP):
            cur = cur.parent
            if cur is None or cur.tag in ("body", "html"):
                break
            links = _card_links(cur, base_host)
            if not links:
                if found is not None:
                    break
                continue
            hrefs = {urljoin(base_url, a.attributes.get("href")).split("#")[0] for a in links}
            text_len = len(clean(cur.text(deep=True) or ""))
            if len(hrefs) > 3 or text_len > MAX_CARD_TEXT * 2:
                break  # we went past the card into the grid
            if found is None:
                found = (cur, links, hrefs)
                continue
            # keep growing the card while it still points at the very same product link(s)
            if hrefs != found[2]:
                break
            found = (cur, links, hrefs)
        if found is not None:
            cards.setdefault(_node_key(found[0]), found)

    products: list[Product] = []
    sigs: Counter = Counter()
    raw: list[tuple[str, Product]] = []
    for card, links, hrefs in cards.values():
        text = clean(card.text(deep=True, separator=" "))
        if len(text) > MAX_CARD_TEXT * 2:
            continue
        cur_prices, old_prices = [], []
        for pn in _price_nodes(card):
            vals = find_prices(pn.text(deep=True))
            if not vals:
                continue
            kind = _price_kind(pn)
            if kind == "current":
                cur_prices.extend(vals)
            elif kind == "old":
                old_prices.extend(vals)
        if not cur_prices:
            continue
        price = min(cur_prices)
        old = max(old_prices) if old_prices else None
        if old is not None and old <= price:
            old = None
        title = _pick_title(card, links)
        if not title:
            continue
        # main link: the one that occurs most / has the title text
        href_counts = Counter(urljoin(base_url, a.attributes.get("href")).split("#")[0] for a in links)
        url = href_counts.most_common(1)[0][0]
        p = Product(url=url, title=title, price=price, old_price=old, image=_pick_image(card, base_url),
                    context=text[:MAX_CARD_TEXT], source="cards")
        sig = _signature(card)
        sigs[sig] += 1
        raw.append((sig, p))

    if not raw:
        return []
    # keep the dominant card shapes: any signature with >=3 members, or everything if page is tiny
    keep = {s for s, c in sigs.items() if c >= 3}
    if not keep:
        keep = set(sigs)
    seen = set()
    for sig, p in raw:
        if sig in keep and p.url not in seen:
            seen.add(p.url)
            products.append(p)
    return products


_SIZE_TOKEN = re.compile(
    r"^(?:\d?xs|xxs|s|m|l|xl|xxl|xxxl|[2-5]xl|\d{2}(?:[.,]5| ?[12]/3| ?½| ?⅓| ?⅔)?|\d{2}/\d{2}|w\d{2}(?: ?l\d{2})?|one ?size|uni|onesize|[smlx]{1,4}/[smlx]{1,4})$",
    re.I,
)
SIZE_CONTAINER_RE = re.compile(r"size|rozmiar|wariant|variant|swatch", re.I)
DISABLED_RE = re.compile(r"disabled|unavailable|out-?of-?stock|sold-?out|niedost|inactive|is-empty|not-available|crossed", re.I)


def html_page_sizes(tree) -> tuple[list[str], list[str]] | None:
    """Heuristic size picker extraction from a product page: (available, all)."""
    body = tree.body
    if body is None:
        return None
    avail, allsz = [], []
    containers = [n for n in body.css("*") if SIZE_CONTAINER_RE.search(_attrs(n))]
    seen_nodes = set()
    for c in containers:
        for n in c.css("button, option, li, label, a, span, div, input"):
            t = clean(n.text(deep=True) or (n.attributes or {}).get("value") or (n.attributes or {}).get("aria-label") or "")
            t = re.sub(r"^(rozmiar|size)\s*:?\s*", "", t, flags=re.I)
            if not t or len(t) > 12 or not _SIZE_TOKEN.match(t):
                continue
            key = (t.upper(), _attrs(n)[:80])
            if key in seen_nodes:
                continue
            seen_nodes.add(key)
            a = n.attributes or {}
            disabled = "disabled" in a or a.get("aria-disabled") == "true" or DISABLED_RE.search(_attrs(n) or "")
            if n.parent is not None and DISABLED_RE.search(_attrs(n.parent) or ""):
                disabled = True
            allsz.append(t)
            if not disabled:
                avail.append(t)
    if len(set(x.upper() for x in allsz)) >= 2:
        return list(dict.fromkeys(avail)), list(dict.fromkeys(allsz))
    return None
