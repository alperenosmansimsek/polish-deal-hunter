"""Telegram delivery for deals (Bot API over plain HTTPS, no extra dependency).

A subscription's `chat_ref` says where its messages go:
    "-1001234567890:42"  -> forum supergroup -1001234567890, topic (message_thread_id) 42
    "-1001234567890"     -> the chat itself (private chat / group without topics)
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request

from .models import Deal, Subscription
from .notifier import Notifier, format_deal

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"
GROUP_GAP = 3.2          # Telegram allows ~20 messages/minute into one group


def parse_chat_ref(chat_ref: str | None) -> tuple[str, int | None]:
    if not chat_ref:
        raise ValueError("subscription has no chat_ref")
    chat, _, thread = str(chat_ref).partition(":")
    return chat, (int(thread) if thread else None)


class TelegramError(Exception):
    def __init__(self, description: str, code: int = 0, retry_after: int | None = None):
        super().__init__(description)
        self.description = description
        self.code = code
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token: str, timeout: int = 30):
        self.token = token
        self.timeout = timeout

    def call(self, method: str, **params) -> dict:
        body = json.dumps({k: v for k, v in params.items() if v is not None}).encode()
        req = urllib.request.Request(API.format(token=self.token, method=method), data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                data = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            try:
                data = json.loads(e.read().decode())
            except Exception:
                raise TelegramError(f"HTTP {e.code}", e.code) from None
        if not data.get("ok"):
            params_ = data.get("parameters") or {}
            raise TelegramError(data.get("description", "unknown error"), data.get("error_code", 0),
                                params_.get("retry_after"))
        return data["result"]

    def call_retrying(self, method: str, **params) -> dict:
        for attempt in range(4):
            try:
                return self.call(method, **params)
            except TelegramError as e:
                if e.retry_after and attempt < 3:          # flood control: wait as told
                    time.sleep(e.retry_after + 1)
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < 3:
                    time.sleep(3 * (attempt + 1))
                    continue
                raise TelegramError(str(e)) from None
        raise TelegramError("retries exhausted")


# errors that mean "this chat/topic is gone or the bot can't post there": stop this subscription's batch
FATAL_CHAT_ERRORS = ("thread not found", "chat not found", "bot was kicked", "not enough rights",
                     "topic_closed", "topic_deleted", "have no rights", "bot is not a member", "chat_write_forbidden")


class TelegramNotifier(Notifier):
    def __init__(self, token: str, client: TelegramClient | None = None, gap: float = GROUP_GAP):
        self.client = client or TelegramClient(token)
        self.gap = gap

    def _send_one(self, chat: str, thread: int | None, deal: Deal):
        text = format_deal(deal)
        p = deal.product
        if p.image and p.image.startswith("http") and len(text) <= 1024:
            try:
                return self.client.call_retrying("sendPhoto", chat_id=chat, message_thread_id=thread,
                                                 photo=p.image, caption=text, parse_mode="HTML")
            except TelegramError as e:
                if any(f in e.description.lower() for f in FATAL_CHAT_ERRORS):
                    raise
                log.debug("sendPhoto failed (%s), falling back to text", e.description)
        return self.client.call_retrying(
            "sendMessage", chat_id=chat, message_thread_id=thread, text=text, parse_mode="HTML",
            link_preview_options={"url": p.url, "prefer_large_media": True})

    def send(self, sub: Subscription, deals: list[Deal]) -> list[Deal]:
        chat, thread = parse_chat_ref(sub.chat_ref)
        delivered: list[Deal] = []
        for i, d in enumerate(deals):
            if i:
                time.sleep(self.gap)
            try:
                self._send_one(chat, thread, d)
                delivered.append(d)
            except TelegramError as e:
                log.warning("telegram: sub #%s %s: %s", sub.id, d.product.url, e.description)
                if any(f in e.description.lower() for f in FATAL_CHAT_ERRORS):
                    break                 # topic deleted / bot removed: the rest would fail too
        return delivered                  # only these count as sent; the rest is retried next run

    def post(self, chat_ref: str, text: str):
        chat, thread = parse_chat_ref(chat_ref)
        return self.client.call_retrying("sendMessage", chat_id=chat, message_thread_id=thread, text=text,
                                         parse_mode="HTML", link_preview_options={"is_disabled": True})
