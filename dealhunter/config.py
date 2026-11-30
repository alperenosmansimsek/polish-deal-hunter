"""Settings. Every value can be overridden with an environment variable DEALHUNTER_<NAME>."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DEALHUNTER_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("DEALHUNTER_DB", DATA_DIR / "dealhunter.db"))
OUTBOX_DIR = DATA_DIR / "outbox"
LOG_DIR = DATA_DIR / "logs"
BROWSER_PROFILE = DATA_DIR / "browser-profile"
SITES_FILE = Path(os.environ.get("DEALHUNTER_SITES", Path(__file__).resolve().parent / "sites.yaml"))


def _env(name: str, default):
    v = os.environ.get(f"DEALHUNTER_{name}")
    if v is None:
        return default
    if isinstance(default, bool):
        return v.lower() in ("1", "true", "yes", "on")
    if isinstance(default, int):
        return int(v)
    if isinstance(default, float):
        return float(v)
    return v


# when the scheduler runs (local time, 24h)
RUN_TIMES = [t.strip() for t in _env("RUN_TIMES", "08:00,14:00,20:00").split(",") if t.strip()]

HTTP_WORKERS = _env("HTTP_WORKERS", 12)          # parallel HTTP fetches (different domains)
HTTP_TIMEOUT = _env("HTTP_TIMEOUT", 25)
PER_DOMAIN_DELAY = _env("PER_DOMAIN_DELAY", 1.5)  # seconds between requests to the same domain
BROWSER_ENABLED = _env("BROWSER_ENABLED", True)   # use real Chrome for sites that block plain HTTP
BROWSER_HEADLESS = _env("BROWSER_HEADLESS", False)   # headless Chrome fails Cloudflare Turnstile; the window is placed off-screen
BROWSER_CHANNEL = _env("BROWSER_CHANNEL", "chrome")  # "chrome" = installed Google Chrome, "" = bundled Chromium
BROWSER_TIMEOUT = _env("BROWSER_TIMEOUT", 35)
MAX_SIZE_CHECKS = _env("MAX_SIZE_CHECKS", 60)    # product pages opened per subscription run to verify sizes
SIZE_UNKNOWN_POLICY = _env("SIZE_UNKNOWN_POLICY", "send")  # send | skip : when sizes cannot be verified
NOTIFY_PRICE_DROPS = _env("NOTIFY_PRICE_DROPS", False)    # re-send an already sent product if it got cheaper
PRICE_DROP_MIN_PCT = _env("PRICE_DROP_MIN_PCT", 10)
SEARCH_PER_BRAND = _env("SEARCH_PER_BRAND", True)  # one search per brand ("kurtka the north face") for better recall
REDISCOVER_AFTER_FAILS = _env("REDISCOVER_AFTER_FAILS", 3)
# First scan of a new subscription can match 1000+ items: send only the best N, remember the rest as
# already seen (later runs then only bring genuinely new listings). 0 = send everything.
FIRST_RUN_MAX = _env("FIRST_RUN_MAX", 40)
# Later runs: at most N messages per subscription per run; the remainder is sent next run. 0 = no limit.
MAX_DEALS_PER_RUN = _env("MAX_DEALS_PER_RUN", 60)
SEED_FILE = Path(__file__).parent / "seed_site_state.json"   # discovered search URLs shipped with the code
SUBSCRIPTIONS_DIR = Path(_env("SUBSCRIPTIONS_DIR", str(Path(__file__).resolve().parent.parent / "subscriptions")))
RETRY_DISCOVERY_DAYS = _env("RETRY_DISCOVERY_DAYS", 7)   # site with no usable search: try again after N days

for d in (DATA_DIR, OUTBOX_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)
