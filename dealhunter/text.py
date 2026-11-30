"""Text helpers shared by extraction and normalization."""
from __future__ import annotations

import re
import unicodedata

_PL_MAP = str.maketrans({
    "ł": "l", "Ł": "l", "ą": "a", "ć": "c", "ę": "e", "ń": "n", "ó": "o",
    "ś": "s", "ź": "z", "ż": "z", "ı": "i", "ş": "s", "ğ": "g", "ç": "c",
    "ö": "o", "ü": "u", "ß": "ss",
})

_WS = re.compile(r"\s+")


def fold(text: str | None) -> str:
    """Lowercase, strip diacritics (Polish/Turkish aware) and collapse whitespace."""
    if not text:
        return ""
    t = text.translate(_PL_MAP).lower()
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return _WS.sub(" ", t).strip()


def clean(text: str | None) -> str:
    if not text:
        return ""
    return _WS.sub(" ", text.replace(" ", " ")).strip()


def split_list(answer: str) -> list[str]:
    """Split a free-text user answer like 'Nike, Adidas; Puma' into items."""
    parts = re.split(r"[,;\n/|]+", answer or "")
    return [p.strip() for p in parts if p.strip()]


ALL_WORDS = {"hepsi", "all", "any", "wszystkie", "wszystko", "dowolne", "dowolny", "her", "tum", "tumu", "*", "-", ""}


def is_all(answer: str | None) -> bool:
    return fold(answer or "") in ALL_WORDS


def contains_word_prefix(haystack_folded: str, prefix_folded: str) -> bool:
    """True if some word in haystack starts with prefix (multi-word prefixes allowed)."""
    if not prefix_folded:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(prefix_folded), haystack_folded) is not None


def contains_word(haystack_folded: str, word_folded: str) -> bool:
    if not word_folded:
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(word_folded) + r"(?![a-z0-9])", haystack_folded) is not None
