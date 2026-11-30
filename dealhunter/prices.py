"""Price parsing for Polish shop formats: '1 299,99 zł', '49 zł', 'PLN 120.00', '1.299,00 zł'."""
from __future__ import annotations

import re

# number followed by currency, or currency followed by number
_NUM = r"\d{1,3}(?:[   .]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
PRICE_RE = re.compile(
    rf"(?P<a>{_NUM})\s*(?:zł|zl|pln)(?![a-z])|(?:pln|zł)\s*(?P<b>{_NUM})",
    re.IGNORECASE,
)

OMNIBUS_RE = re.compile(r"najni[zż]sz|30\s*dni|omnibus|lowest price|ostatnich", re.I)
INSTALLMENT_RE = re.compile(r"\brat[ayę]?\b|/\s*mies|mies\.|miesi[eę]cznie|x\s*\d+\s*rat", re.I)
SHIPPING_RE = re.compile(r"dostaw|wysy[lł]k|darmow|shipping|od\s+\d+\s*z[lł]\s*zam", re.I)


def parse_number(s: str) -> float | None:
    s = s.strip().replace(" ", " ").replace(" ", " ")
    if not s:
        return None
    # "1 299,99" / "1.299,99" / "1,299.99" / "1299.99" / "1299,9"
    if re.fullmatch(r"\d{1,3}(?:[ .]\d{3})+(?:,\d{1,2})?", s):
        s = s.replace(" ", "").replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:[ ,]\d{3})+(?:\.\d{1,2})?", s):
        s = s.replace(" ", "").replace(",", "")
    else:
        s = s.replace(" ", "").replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if 0 < v < 1_000_000 else None


def find_prices(text: str) -> list[float]:
    out = []
    for m in PRICE_RE.finditer(text or ""):
        v = parse_number(m.group("a") or m.group("b") or "")
        if v is not None:
            out.append(v)
    return out


def to_price(value) -> float | None:
    """Accept numbers, numeric strings, or price strings with currency."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if 0 < v < 1_000_000 else None
    if isinstance(value, str):
        ps = find_prices(value)
        if ps:
            return ps[0]
        return parse_number(re.sub(r"[^\d.,\s]", "", value))
    if isinstance(value, dict):
        for k in ("amount", "value", "price", "current", "gross", "final"):
            if k in value:
                v = to_price(value[k])
                if v:
                    # amounts in grosze (minor units)
                    if isinstance(value.get(k), int) and value.get("divisor") in (100, "100"):
                        v = v / 100
                    return v
    return None

SAVINGS_RE = re.compile(r"taniej|oszcz[eę]dz|rabat|zni[zż]k|\bkod\b|kupon|cashback|zwrot|save|zap[lł]a[cć]|^\s*[-−–]\s*\d", re.I)
