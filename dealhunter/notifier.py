"""Where found deals go. Telegram (or anything else) plugs in by implementing Notifier.send()."""
from __future__ import annotations

import html
import json
import logging
from datetime import datetime

from . import config
from .models import Deal, Subscription

log = logging.getLogger(__name__)


def format_deal(deal: Deal, html_mode: bool = True) -> str:
    """Telegram-ready message (parse_mode=HTML) for one deal."""
    p = deal.product
    esc = html.escape if html_mode else (lambda s: s)
    lines = []
    head = esc(p.title)
    lines.append(f"<b>{head}</b>" if html_mode else head)
    price = f"{p.price:,.2f} zł".replace(",", " ").replace(".", ",") if p.price else "?"
    if p.old_price and p.discount_pct:
        old = f"{p.old_price:,.2f} zł".replace(",", " ").replace(".", ",")
        lines.append(f"💰 {price}  (<s>{old}</s>, -{p.discount_pct}%)" if html_mode else f"💰 {price} (was {old}, -{p.discount_pct}%)")
    else:
        lines.append(f"💰 {price}")
    if deal.reason == "price_drop" and deal.previous_price:
        lines.append(f"📉 Price dropped: {deal.previous_price:.2f} → {p.price:.2f} zł")
    meta = []
    if p.brand:
        meta.append(esc(p.brand))
    meta.append(f"🏬 {esc(p.site)}")
    lines.append(" · ".join(meta))
    if p.sizes:
        lines.append("📏 " + esc(", ".join(p.sizes[:15])))
    elif deal.size_note:
        lines.append("📏 " + esc(deal.size_note))
    lines.append(esc(p.url) if not html_mode else f'<a href="{html.escape(p.url, quote=True)}">View product</a>')
    return "\n".join(lines)


class Notifier:
    def send(self, sub: Subscription, deals: list[Deal]) -> list[Deal] | None:
        """Deliver deals. Return the deals that were delivered (None = all).
        Only delivered deals are marked as sent, so failed ones are retried next run."""
        raise NotImplementedError


class ConsoleNotifier(Notifier):
    def send(self, sub, deals):
        print(f"\n=== #{sub.id} {sub.title()} — {len(deals)} new products ===")
        for d in deals:
            print(format_deal(d, html_mode=False))
            print("-" * 60)
        return None


class JsonlNotifier(Notifier):
    """Appends every deal to data/outbox/sub_<id>.jsonl — a queue another process (e.g. the bot) can consume."""

    def send(self, sub, deals):
        path = config.OUTBOX_DIR / f"sub_{sub.id}.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            for d in deals:
                rec = {"ts": datetime.now().isoformat(timespec="seconds"), "subscription_id": sub.id,
                       "chat_ref": sub.chat_ref, "reason": d.reason, "previous_price": d.previous_price,
                       "size_note": d.size_note, "message_html": format_deal(d), **d.product.to_dict()}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return None


class MultiNotifier(Notifier):
    def __init__(self, *notifiers: Notifier):
        self.notifiers = notifiers

    def send(self, sub, deals):
        delivered = None
        for n in self.notifiers:
            r = n.send(sub, deals)
            if r is not None:
                delivered = r if delivered is None else [d for d in delivered if d in r]
        return delivered


def default_notifier(console: bool = True) -> Notifier:
    ns: list[Notifier] = [JsonlNotifier()]
    if console:
        ns.insert(0, ConsoleNotifier())
    return MultiNotifier(*ns)
