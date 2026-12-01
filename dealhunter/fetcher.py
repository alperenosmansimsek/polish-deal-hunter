"""Page fetching.

Tier 1: curl_cffi with a real Chrome TLS/HTTP2 fingerprint (fast, passes most bot walls).
Tier 2: real Google Chrome driven by Playwright with a persistent profile (JS-rendered shops,
        Cloudflare/DataDome challenges). Cookies earned there are reused on later runs.
"""
from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import dataclass

from curl_cffi import requests as creq

from . import config

log = logging.getLogger(__name__)

BLOCK_MARKERS = re.compile(
    r"cf-chl|challenge-platform|just a moment\.\.\.|checking your browser|captcha-delivery|datadome|"
    r"px-captcha|perimeterx|access denied|request unsuccessful|incapsula|_incapsula_|"
    r"are you a robot|jesteś robotem|potwierdź, że jesteś człowiekiem|verify you are human|"
    r"enable javascript and cookies|challenges\.cloudflare\.com/turnstile|przeprowadzanie weryfikacji|bot protection|ddos-guard|sucuri website firewall",
    re.I,
)

HEADERS = {
    "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.7,en;q=0.6",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
}

IMPERSONATE = ["chrome", "chrome131", "safari", "edge101"]


@dataclass
class Page:
    url: str           # final URL after redirects
    status: int
    html: str
    mode: str          # http | browser
    blocked: bool = False
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.blocked and bool(self.html)


def looks_blocked(status: int, html: str) -> bool:
    if status in (401, 403, 429, 503):
        return True
    head = html[:30000]
    if len(html) < 60000 and BLOCK_MARKERS.search(head):
        return True
    return False


def looks_js_shell(html: str) -> bool:
    """Page is an empty client-side app (needs a browser to render products)."""
    if len(html) < 4000:
        return True
    body_text = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html[:400000], flags=re.S)
    words = len(body_text.split())
    return words < 150


class DomainThrottle:
    def __init__(self, delay: float):
        self.delay = delay
        self._locks: dict[str, threading.Lock] = {}
        self._last: dict[str, float] = {}
        self._guard = threading.Lock()

    def lock(self, host: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(host, threading.Lock())

    def wait(self, host: str):
        last = self._last.get(host, 0)
        gap = self.delay + random.uniform(0, self.delay * 0.6)
        sleep = last + gap - time.time()
        if sleep > 0:
            time.sleep(sleep)
        self._last[host] = time.time()


class HttpFetcher:
    def __init__(self):
        self.throttle = DomainThrottle(config.PER_DOMAIN_DELAY)
        self._local = threading.local()

    def _session(self, imp: str):
        sessions = getattr(self._local, "sessions", None)
        if sessions is None:
            sessions = self._local.sessions = {}
        if imp not in sessions:
            sessions[imp] = creq.Session(impersonate=imp, headers=HEADERS, timeout=config.HTTP_TIMEOUT)
        return sessions[imp]

    def get(self, url: str, host: str) -> Page:
        last: Page | None = None
        with self.throttle.lock(host):
            for attempt, imp in enumerate(IMPERSONATE[:3]):
                self.throttle.wait(host)
                try:
                    r = self._session(imp).get(url, allow_redirects=True)
                    html = r.text or ""
                    page = Page(url=str(r.url), status=r.status_code, html=html, mode="http",
                                blocked=looks_blocked(r.status_code, html))
                except Exception as e:  # network errors, TLS errors, timeouts
                    page = Page(url=url, status=0, html="", mode="http", error=str(e)[:200])
                if page.ok or not page.blocked:
                    return page        # success, or a real error (404/500/DNS) another fingerprint won't fix
                last = page            # blocked -> retry with a different browser fingerprint
        return last  # type: ignore[return-value]


class BrowserFetcher:
    """Single real-Chrome instance. Not thread safe: use from one thread only."""

    def __init__(self, headless: bool | None = None):
        self.headless = config.BROWSER_HEADLESS if headless is None else headless
        self._pw = None
        self._ctx = None

    def _start(self):
        if self._ctx is not None:
            return
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        kwargs = dict(
            user_data_dir=str(config.BROWSER_PROFILE),
            headless=self.headless,
            locale="pl-PL",
            timezone_id="Europe/Warsaw",
            viewport={"width": 1440, "height": 900},
            args=["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"],
            ignore_default_args=["--enable-automation"],
        )
        if not self.headless and not getattr(self, "_visible", False):
            kwargs["args"] = kwargs["args"] + ["--window-position=-32000,-32000", "--window-size=1440,900"]
        if config.BROWSER_CHANNEL:
            kwargs["channel"] = config.BROWSER_CHANNEL
        try:
            self._ctx = self._pw.chromium.launch_persistent_context(**kwargs)
        except Exception:
            kwargs.pop("channel", None)   # Chrome not installed -> bundled Chromium
            self._ctx = self._pw.chromium.launch_persistent_context(**kwargs)
        self._ctx.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        self._ctx.set_default_timeout(config.BROWSER_TIMEOUT * 1000)
        # don't download heavy media
        self._ctx.route(re.compile(r"\.(mp4|webm|woff2?|ttf|otf)(\?|$)"), lambda route: route.abort())

    def get(self, url: str, wait_for_products: bool = True) -> Page:
        try:
            self._start()
        except Exception as e:
            return Page(url=url, status=0, html="", mode="browser", error=f"browser start failed: {e}"[:300])
        page = self._ctx.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded")
            status = resp.status if resp else 0
            # give challenges / client rendering time; stop early once prices show up
            deadline = time.time() + config.BROWSER_TIMEOUT
            html = ""
            last_len = -1
            stable = 0
            unblocked_at = None
            while time.time() < deadline:
                page.wait_for_timeout(1200)
                try:
                    page.mouse.wheel(0, 2500)
                except Exception:
                    pass
                html = page.content()
                if looks_blocked(200, html):
                    unblocked_at = None
                    continue                      # challenge still running: keep waiting until deadline
                if not wait_for_products:
                    break
                unblocked_at = unblocked_at or time.time()
                stable = stable + 1 if len(html) == last_len else 0
                last_len = len(html)
                has_prices = re.search(r"\d\s?(zł|PLN)", html) is not None
                if has_prices and stable >= 1:
                    break                         # products rendered and DOM settled
                if not has_prices and (stable >= 3 or time.time() - unblocked_at > 10):
                    break                         # nothing is coming (no results / not a listing)
            html = page.content()
            if status in (403, 429, 503) and not looks_blocked(200, html):
                status = 200   # challenge solved in-page
            return Page(url=page.url, status=status or 200, html=html, mode="browser",
                        blocked=looks_blocked(200, html))
        except Exception as e:
            return Page(url=url, status=0, html="", mode="browser", error=str(e)[:200])
        finally:
            try:
                page.close()
            except Exception:
                pass

    def interactive(self, url: str):
        """Open a visible window so the user can pass a CAPTCHA once; cookies are kept in the profile."""
        self.headless = False
        self._visible = True
        self._start()
        page = self._ctx.new_page()
        page.goto(url)
        input(f"Opened {url} in the browser. Press Enter after passing the verification...")
        page.close()

    def close(self):
        try:
            if self._ctx:
                self._ctx.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._ctx = self._pw = None
