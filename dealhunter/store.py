"""SQLite persistence: subscriptions, already-sent products, per-site state, size cache."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from urllib.parse import parse_qs, unquote, urlparse

from . import config
from .models import Product, Subscription
from .text import fold

SCHEMA = """
CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, keyword TEXT NOT NULL,
    brands TEXT NOT NULL DEFAULT '[]', genders TEXT NOT NULL DEFAULT '[]',
    sizes TEXT NOT NULL DEFAULT '[]', colors TEXT NOT NULL DEFAULT '[]',
    price_min REAL, price_max REAL, categories TEXT NOT NULL DEFAULT '[]',
    active INTEGER NOT NULL DEFAULT 1, chat_ref TEXT,
    created_at TEXT NOT NULL, last_run_at TEXT
);
CREATE TABLE IF NOT EXISTS seen (
    sub_id INTEGER NOT NULL, key TEXT NOT NULL,
    url TEXT, title TEXT, site TEXT,
    first_price REAL, last_price REAL, sent_price REAL,
    first_seen TEXT, last_seen TEXT,
    PRIMARY KEY (sub_id, key)
);
CREATE TABLE IF NOT EXISTS site_state (
    domain TEXT PRIMARY KEY,
    mode TEXT,                 -- http | browser | dead
    search_template TEXT,
    last_ok TEXT, last_error TEXT, fail_count INTEGER NOT NULL DEFAULT 0,
    last_count INTEGER,
    discover_failed_at TEXT    -- auto-discovery found nothing: don't retry on every run
);
CREATE TABLE IF NOT EXISTS size_cache (
    url TEXT PRIMARY KEY, available TEXT, all_sizes TEXT, checked_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sub_id INTEGER, started_at TEXT, finished_at TEXT,
    sites_ok INTEGER, sites_failed INTEGER, products INTEGER, matched INTEGER, sent INTEGER, notes TEXT
);
"""

_TRACKING_PARAMS = re.compile(r"^(utm_|ref|search_reason|referrer|spm|gclid|fbclid|sr|qid|dib|keywords|crid|sprefix|pd_rd|pf_rd|_encoding|th|psc|sp_csd|aref|source|from|position|pos|list|query|q|lb|reason|clk)", re.I)


def canonical_url(url: str) -> str:
    """Stable identity for a product URL (tracking params removed, redirect wrappers unwrapped)."""
    u = urlparse(url)
    qs = parse_qs(u.query)
    for k in ("url", "u", "redirect", "redirectUrl", "dest", "target"):
        if k in qs and qs[k] and ("/" in qs[k][0]):
            inner = unquote(qs[k][0])
            if inner.startswith("/"):
                inner = f"{u.scheme}://{u.netloc}{inner}"
            if inner.startswith("http"):
                return canonical_url(inner)
    host = u.netloc.lower().removeprefix("www.")
    path = u.path.rstrip("/")
    m = re.search(r"/dp/([A-Z0-9]{10})", path)          # amazon
    if m:
        return f"{host}/dp/{m.group(1)}"
    keep = sorted((k, v[0]) for k, v in qs.items() if not _TRACKING_PARAMS.match(k))
    q = "&".join(f"{k}={v}" for k, v in keep)
    return f"{host}{path}" + (f"?{q}" if q else "")


def title_key(site: str, title: str, price: float | None = None) -> str:
    """Fallback identity for shops whose product links carry rotating tracking tokens."""
    return "t:" + site + ":" + re.sub(r"[^a-z0-9]+", "", fold(title))[:120] + f":{round(price or 0)}"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, path=None):
        self.path = str(path or config.DB_PATH)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(site_state)")}
        if "discover_failed_at" not in cols:   # databases created by older versions
            self.conn.execute("ALTER TABLE site_state ADD COLUMN discover_failed_at TEXT")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _one(self, sql, params=()):
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def _all(self, sql, params=()):
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    # ---------------------------------------------------------- subscriptions
    def add_subscription(self, s: Subscription) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO subscriptions(name, keyword, brands, genders, sizes, colors, price_min, price_max, categories, active, chat_ref, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (s.name, s.keyword, json.dumps(s.brands, ensure_ascii=False), json.dumps(s.genders), json.dumps(s.sizes),
                 json.dumps(s.colors), s.price_min, s.price_max, json.dumps(s.categories), int(s.active), s.chat_ref, now()))
            self.conn.commit()
            s.id = cur.lastrowid
            return s.id

    def update_subscription(self, s: Subscription):
        with self._lock:
            self.conn.execute(
                "UPDATE subscriptions SET name=?, keyword=?, brands=?, genders=?, sizes=?, colors=?, price_min=?, price_max=?,"
                " categories=?, active=?, chat_ref=? WHERE id=?",
                (s.name, s.keyword, json.dumps(s.brands, ensure_ascii=False), json.dumps(s.genders), json.dumps(s.sizes),
                 json.dumps(s.colors), s.price_min, s.price_max, json.dumps(s.categories), int(s.active), s.chat_ref, s.id))
            self.conn.commit()

    def get_subscription(self, sub_id: int) -> Subscription | None:
        row = self._one("SELECT * FROM subscriptions WHERE id=?", (sub_id,))
        return Subscription.from_row(row) if row else None

    def list_subscriptions(self, active_only=False) -> list[Subscription]:
        q = "SELECT * FROM subscriptions" + (" WHERE active=1" if active_only else "") + " ORDER BY id"
        return [Subscription.from_row(r) for r in self._all(q)]

    def delete_subscription(self, sub_id: int):
        with self._lock:
            self.conn.execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
            self.conn.execute("DELETE FROM seen WHERE sub_id=?", (sub_id,))
            self.conn.commit()

    def mark_run(self, sub_id: int):
        with self._lock:
            self.conn.execute("UPDATE subscriptions SET last_run_at=? WHERE id=?", (now(), sub_id))
            self.conn.commit()

    # ------------------------------------------------------------------- seen
    def seen_lookup(self, sub_id: int, p: Product) -> sqlite3.Row | None:
        k1 = canonical_url(p.url)
        k2 = title_key(p.site, p.title, p.price)
        return self._one("SELECT * FROM seen WHERE sub_id=? AND key IN (?, ?) LIMIT 1", (sub_id, k1, k2))

    def record_sent(self, sub_id: int, p: Product):
        ts = now()
        with self._lock:
            for key in (canonical_url(p.url), title_key(p.site, p.title, p.price)):
                self.conn.execute(
                    "INSERT INTO seen(sub_id, key, url, title, site, first_price, last_price, sent_price, first_seen, last_seen)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(sub_id, key) DO UPDATE SET last_price=excluded.last_price,"
                    " sent_price=excluded.sent_price, last_seen=excluded.last_seen",
                    (sub_id, key, p.url, p.title, p.site, p.price, p.price, p.price, ts, ts))
            self.conn.commit()

    def touch_seen(self, sub_id: int, p: Product):
        with self._lock:
            self.conn.execute("UPDATE seen SET last_price=?, last_seen=? WHERE sub_id=? AND key IN (?, ?)",
                              (p.price, now(), sub_id, canonical_url(p.url), title_key(p.site, p.title, p.price)))
            self.conn.commit()

    def seen_count(self, sub_id: int) -> int:
        return self._one("SELECT COUNT(*) FROM seen WHERE sub_id=? AND key NOT LIKE 't:%'", (sub_id,))[0]

    # ------------------------------------------------------------- site state
    def site_state(self, domain: str) -> dict:
        row = self._one("SELECT * FROM site_state WHERE domain=?", (domain,))
        return dict(row) if row else {"domain": domain, "mode": None, "search_template": None, "fail_count": 0}

    def set_site_state(self, domain: str, **fields):
        with self._lock:
            st = self.site_state(domain)
            st.update(fields)
            self.conn.execute(
                "INSERT INTO site_state(domain, mode, search_template, last_ok, last_error, fail_count, last_count, discover_failed_at)"
                " VALUES (:domain, :mode, :search_template, :last_ok, :last_error, :fail_count, :last_count, :discover_failed_at)"
                " ON CONFLICT(domain) DO UPDATE SET mode=excluded.mode, search_template=excluded.search_template,"
                " last_ok=excluded.last_ok, last_error=excluded.last_error, fail_count=excluded.fail_count,"
                " last_count=excluded.last_count, discover_failed_at=excluded.discover_failed_at",
                {"domain": domain, "mode": st.get("mode"), "search_template": st.get("search_template"),
                 "last_ok": st.get("last_ok"), "last_error": st.get("last_error"),
                 "fail_count": st.get("fail_count") or 0, "last_count": st.get("last_count"),
                 "discover_failed_at": st.get("discover_failed_at")})
            self.conn.commit()

    def all_site_states(self) -> list[dict]:
        return [dict(r) for r in self._all("SELECT * FROM site_state ORDER BY domain")]

    # ------------------------------------------------------------- size cache
    def cached_sizes(self, url: str, max_age_hours: int = 10):
        row = self._one("SELECT * FROM size_cache WHERE url=?", (url,))
        if not row:
            return None
        if datetime.fromisoformat(row["checked_at"]) < datetime.now() - timedelta(hours=max_age_hours):
            return None
        return (json.loads(row["available"]) if row["available"] is not None else None,
                json.loads(row["all_sizes"]) if row["all_sizes"] is not None else None)

    def prune(self, size_cache_days: int = 2, runs_keep: int = 500):
        """Keep the database small (it travels between CI runs)."""
        with self._lock:
            cutoff = (datetime.now() - timedelta(days=size_cache_days)).isoformat(timespec="seconds")
            self.conn.execute("DELETE FROM size_cache WHERE checked_at < ?", (cutoff,))
            self.conn.execute("DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)", (runs_keep,))
            self.conn.commit()

    def checkpoint(self):
        """Fold the WAL into the main file so copying dealhunter.db alone is enough."""
        with self._lock:
            self.conn.commit()
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def seed_site_states(self, rows: list[dict]) -> int:
        """Load discovered search URLs for sites this database knows nothing about yet."""
        n = 0
        for r in rows:
            if self._one("SELECT 1 FROM site_state WHERE domain=?", (r["domain"],)) is None:
                self.set_site_state(r["domain"], **{k: v for k, v in r.items() if k != "domain"})
                n += 1
        return n

    def cache_sizes(self, url: str, available, all_sizes):
        with self._lock:
            self.conn.execute(
                "INSERT INTO size_cache(url, available, all_sizes, checked_at) VALUES (?,?,?,?)"
                " ON CONFLICT(url) DO UPDATE SET available=excluded.available, all_sizes=excluded.all_sizes, checked_at=excluded.checked_at",
                (url, json.dumps(available) if available is not None else None,
                 json.dumps(all_sizes) if all_sizes is not None else None, now()))
            self.conn.commit()

    # ------------------------------------------------------------------- runs
    def log_run(self, sub_id, started, sites_ok, sites_failed, products, matched, sent, notes=""):
        with self._lock:
            self.conn.execute("INSERT INTO runs(sub_id, started_at, finished_at, sites_ok, sites_failed, products, matched, sent, notes)"
                              " VALUES (?,?,?,?,?,?,?,?,?)", (sub_id, started, now(), sites_ok, sites_failed, products, matched, sent, notes))
            self.conn.commit()
