"""Subscriptions as files in the repo (written by the Telegram wizard worker).

subscriptions/<chat>_<thread>.json:
{
  "id": "-1001234567890:42",            # chat_ref: where the deals are posted
  "title": "Kurtka | The North Face, Columbia | M, L | max 900",
  "answers": {"keyword": "kurtka", "brands": "The North Face, Columbia", "genders": "meskie, unisex",
              "sizes": "M, L", "colors": "hepsi", "price": "max 900"},
  "active": true,
  "created_at": "2026-11-30T10:00:00Z"
}
The raw answers are normalized here, with the same parsers the CLI wizard uses, so the worker
stays dumb and every normalization rule lives in one place (normalize.py).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from .models import Subscription
from .normalize import parse_colors, parse_genders, parse_price_range, parse_sizes
from .store import Store
from .text import is_all, split_list

log = logging.getLogger(__name__)


def subscription_from_answers(answers: dict, chat_ref: str, name: str = "", active: bool = True) -> Subscription:
    brands = answers.get("brands") or ""
    lo, hi = parse_price_range(answers.get("price") or "")
    return Subscription(
        keyword=(answers.get("keyword") or "").strip(),
        brands=[] if is_all(brands) else split_list(brands),
        genders=parse_genders(answers.get("genders") or ""),
        sizes=parse_sizes(answers.get("sizes") or ""),
        colors=parse_colors(answers.get("colors") or ""),
        price_min=lo, price_max=hi, name=name, chat_ref=chat_ref, active=active)


def load_files(directory: Path) -> list[Subscription]:
    subs = []
    for f in sorted(Path(directory).glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            s = subscription_from_answers(d["answers"], str(d["id"]), d.get("title", ""), d.get("active", True))
            if not s.keyword:
                raise ValueError("empty keyword")
            subs.append(s)
        except Exception as e:  # one broken file must not stop the others
            log.error("skipping %s: %s", f.name, e)
    return subs


def sync(store: Store, directory: Path) -> list[Subscription]:
    """Make the database match the files. Matching is by chat_ref, so a subscription keeps its
    database id — and its 'already sent' history — when its filters are edited."""
    wanted = {s.chat_ref: s for s in load_files(directory)}
    existing = {s.chat_ref: s for s in store.list_subscriptions() if s.chat_ref}
    for ref, s in wanted.items():
        old = existing.get(ref)
        if old is None:
            s.id = store.add_subscription(s)
            log.info("new subscription #%s %s", s.id, ref)
        else:
            s.id, s.created_at = old.id, old.created_at
            store.update_subscription(s)
    for ref, old in existing.items():
        if ref not in wanted:            # file deleted (/sil) -> forget it and its history
            store.delete_subscription(old.id)
            log.info("removed subscription #%s %s", old.id, ref)
    return [s for s in store.list_subscriptions() if s.chat_ref in wanted]
