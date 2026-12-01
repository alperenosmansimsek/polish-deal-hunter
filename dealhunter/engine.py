"""Run subscriptions: search every relevant shop, filter, de-duplicate, notify."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

from . import config
from .browser_worker import BrowserWorker
from .discovery import discover
from .extract import extract_products, extract_sizes
from .fetcher import HttpFetcher, Page, looks_js_shell
from .filters import check
from .models import Deal, Product, Subscription
from .normalize import ALL_CATEGORIES, canonical_brand, resolve_keyword
from .notifier import Notifier
from .sites import Site, fill_template, load_sites
from .store import Store, canonical_url, now

log = logging.getLogger(__name__)


@dataclass
class SiteResult:
    site: Site
    products: list[Product] = field(default_factory=list)
    ok: bool = False
    note: str = ""
    mode: str | None = None


class Engine:
    def __init__(self, store: Store, notifier: Notifier, sites: list[Site] | None = None,
                 use_browser: bool | None = None):
        self.store = store
        self.notifier = notifier
        self.sites = sites if sites is not None else load_sites()
        self.http = HttpFetcher()
        self.use_browser = config.BROWSER_ENABLED if use_browser is None else use_browser
        self.browser = BrowserWorker() if self.use_browser else None
        self._page_cache: dict[str, Page] = {}
        self._cache_lock = threading.Lock()
        self._discover_locks: dict[str, threading.Lock] = {}

    def close(self):
        if self.browser:
            self.browser.close()

    # ------------------------------------------------------------- fetching
    def fetch(self, site: Site, url: str, prefer: str | None = None) -> Page:
        ck = f"{prefer or 'auto'}|{url}"
        with self._cache_lock:
            if ck in self._page_cache:
                return self._page_cache[ck]
        state_mode = site.mode or self.store.site_state(site.key).get("mode")
        mode = prefer or state_mode
        page: Page
        if mode == "browser" and self.browser:
            page = self.browser.get(url)
        else:
            page = self.http.get(url, site.host)
            needs_browser = page.blocked or (page.ok and looks_js_shell(page.html))
            if needs_browser and self.browser and site.mode != "http":
                bpage = self.browser.get(url)
                if bpage.ok:
                    page = bpage
        if page.ok:
            with self._cache_lock:
                self._page_cache[ck] = page
        return page

    def fetch_products(self, site: Site, url: str) -> tuple[Page, list[Product]]:
        """Fetch a listing and extract products; if plain HTTP gives a page without products
        (client-side rendered shop), retry once in the real browser."""
        page = self.fetch(site, url)
        prods = extract_products(page.html, page.url) if page.ok else []
        if not prods and page.mode == "http" and page.status != 404 and self.browser and site.mode != "http":
            bpage = self.fetch(site, url, "browser")
            bprods = extract_products(bpage.html, bpage.url) if bpage.ok else []
            if bprods or (bpage.ok and not page.ok):
                return bpage, bprods
        return page, prods

    # ------------------------------------------------------------ templates
    def search_template(self, site: Site, force: bool = False) -> tuple[str | None, str]:
        if site.search:
            return site.search, "yaml"
        st = self.store.site_state(site.key)
        if st.get("search_template"):
            return st["search_template"], "cached"
        failed_at = st.get("discover_failed_at")
        if failed_at and not force:
            try:
                age_days = (datetime.now() - datetime.fromisoformat(failed_at)).total_seconds() / 86400
            except ValueError:
                age_days = 1e9
            if age_days < config.RETRY_DISCOVERY_DAYS:
                return None, f"skipped (no search found {age_days:.0f}d ago: {st.get('last_error') or ''})"[:200]
        lock = self._discover_locks.setdefault(site.key, threading.Lock())
        with lock:
            st = self.store.site_state(site.key)
            if st.get("search_template"):
                return st["search_template"], "cached"
            tpl, mode, note = discover(site, lambda u, m: self.fetch(site, u, m), use_browser=self.browser is not None)
            if tpl:
                self.store.set_site_state(site.key, search_template=tpl, mode=mode, last_error=None,
                                          discover_failed_at=None)
                log.info("discovered %s -> %s (%s)", site.domain, tpl, note)
                return tpl, "discovered"
            self.store.set_site_state(site.key, last_error=note, fail_count=(st.get("fail_count") or 0) + 1,
                                      discover_failed_at=datetime.now().isoformat(timespec="seconds"))
            return None, note

    # ---------------------------------------------------------- site choice
    def select_sites(self, sub: Subscription, spec: dict) -> list[Site]:
        if sub.categories:
            cats = set(sub.categories)
        elif spec["cats"]:
            cats = set(spec["cats"]) | {"marketplace"}
        else:
            cats = set(ALL_CATEGORIES)
        wanted_brands = {canonical_brand(b) for b in sub.brands}
        out = []
        for s in self.sites:
            if not s.enabled or not (set(s.cats) & cats):
                continue
            if s.brand and wanted_brands and canonical_brand(s.brand) not in wanted_brands:
                continue
            st = self.store.site_state(s.key)
            if st.get("mode") == "dead":
                continue
            out.append(s)
        return out

    def queries_for(self, sub: Subscription, spec: dict, site: Site) -> list[str]:
        base = spec["query"]
        if sub.brands and config.SEARCH_PER_BRAND and not site.brand:
            return [f"{base} {b}" for b in sub.brands]
        return [base]

    # ------------------------------------------------------------- scanning
    def scan_site(self, site: Site, queries: list[str]) -> SiteResult:
        res = SiteResult(site=site)
        tpl, how = self.search_template(site)
        if not tpl:
            res.note = f"no search url: {how}"
            return res
        errors = []
        urls = [fill_template(t.strip(), q) for q in queries for t in tpl.split("||") if t.strip()]
        for url in urls:
            page, prods = self.fetch_products(site, url)
            if not page.ok:
                errors.append(f"{page.status}{' blocked' if page.blocked else ''}{' ' + page.error if page.error else ''}")
                continue
            res.mode = page.mode
            for p in prods:
                p.site = site.domain
                if site.brand and not p.brand:
                    p.brand = site.brand
            res.products.extend(prods)
            res.ok = True
        st = self.store.site_state(site.key)
        if res.ok:
            self.store.set_site_state(site.key, mode=res.mode, last_ok=now(), fail_count=0,
                                      last_count=len(res.products), last_error=None)
            res.note = f"{len(res.products)} products via {res.mode}"
        else:
            fails = (st.get("fail_count") or 0) + 1
            fields = {"fail_count": fails, "last_error": "; ".join(errors)[:300]}
            if fails >= config.REDISCOVER_AFTER_FAILS and how != "yaml":
                fields["search_template"] = None   # maybe the shop changed its search URL
            self.store.set_site_state(site.key, **fields)
            res.note = "failed: " + "; ".join(errors)[:200]
        return res

    # ------------------------------------------------------------ run logic
    def run_subscription(self, sub: Subscription, dry_run: bool = False, progress=None) -> list[Deal]:
        started = now()
        t0 = time.time()
        spec = resolve_keyword(sub.keyword)
        sites = self.select_sites(sub, spec)
        log.info("sub #%s '%s': scanning %d sites", sub.id, sub.title(), len(sites))
        results: list[SiteResult] = []
        with ThreadPoolExecutor(max_workers=config.HTTP_WORKERS) as pool:
            futs = {pool.submit(self.scan_site, s, self.queries_for(sub, spec, s)): s for s in sites}
            for i, f in enumerate(as_completed(futs), 1):
                s = futs[f]
                try:
                    r = f.result()
                except Exception as e:
                    log.exception("site %s crashed", s.domain)
                    r = SiteResult(site=s, note=f"crash: {e}")
                results.append(r)
                if progress:
                    progress(i, len(sites), r)

        # filter + dedupe
        candidates: dict[str, tuple[Product, bool]] = {}
        total = 0
        for r in results:
            for p in r.products:
                total += 1
                v = check(p, sub, spec)
                if not v.ok:
                    continue
                k = canonical_url(p.url)
                if k not in candidates or (p.price or 1e9) < (candidates[k][0].price or 1e9):
                    candidates[k] = (p, v.size_unknown)

        deals: list[Deal] = []
        need_size: list[Product] = []
        for p, size_unknown in candidates.values():
            seen = self.store.seen_lookup(sub.id, p) if sub.id else None
            if seen:
                if (config.NOTIFY_PRICE_DROPS and seen["sent_price"] and p.price
                        and p.price <= seen["sent_price"] * (1 - config.PRICE_DROP_MIN_PCT / 100)):
                    deals.append(Deal(sub.id, p, reason="price_drop", previous_price=seen["sent_price"]))
                elif not dry_run:
                    self.store.touch_seen(sub.id, p)
                continue
            if size_unknown:
                need_size.append(p)
            else:
                deals.append(Deal(sub.id, p))

        deals.extend(self._verify_sizes(sub, need_size))

        # verified size first, then biggest discount, then cheapest
        deals.sort(key=lambda d: (d.size_note is not None, -(d.product.discount_pct or 0), d.product.price or 0))
        first_run = bool(sub.id) and self.store.seen_count(sub.id) == 0
        limit = config.FIRST_RUN_MAX if first_run else config.MAX_DEALS_PER_RUN
        baseline: list[Deal] = []
        if limit and len(deals) > limit:
            if first_run:
                baseline = deals[limit:]          # remembered silently, never sent
            deals = deals[:limit]                 # (later runs: the rest simply waits for the next run)
        self.last_baseline = len(baseline)
        sent = 0
        if deals and not dry_run:
            delivered = self.notifier.send(sub, deals)
            for d in (delivered if delivered is not None else deals):
                self.store.record_sent(sub.id, d.product)
                sent += 1
            for d in baseline:
                self.store.record_sent(sub.id, d.product)
        if not dry_run and sub.id:
            self.store.mark_run(sub.id)
            ok = sum(1 for r in results if r.ok)
            self.store.log_run(sub.id, started, ok, len(results) - ok, total, len(candidates), sent,
                               f"{time.time() - t0:.0f}s")
        self.last_results = results
        return deals

    def _verify_sizes(self, sub: Subscription, products: list[Product]) -> list[Deal]:
        from .normalize import sizes_match
        out: list[Deal] = []
        to_check = products[: config.MAX_SIZE_CHECKS]
        rest = products[config.MAX_SIZE_CHECKS:]
        site_by_domain = {s.domain: s for s in self.sites}

        def work(p: Product):
            cached = self.store.cached_sizes(p.url)
            if cached is not None:
                return p, cached
            site = site_by_domain.get(p.site) or Site(domain=p.site)
            page = self.fetch(site, p.url)
            if not page.ok:
                return p, (None, None)
            r = extract_sizes(page.html)
            avail, allsz = (r if r else (None, None))
            self.store.cache_sizes(p.url, avail, allsz)
            return p, (avail, allsz)

        with ThreadPoolExecutor(max_workers=config.HTTP_WORKERS) as pool:
            for p, (avail, allsz) in pool.map(work, to_check):
                if avail is not None and allsz:
                    p.sizes = avail
                    m = sizes_match(sub.sizes, avail)
                    if m:
                        out.append(Deal(sub.id, p))
                    continue
                if config.SIZE_UNKNOWN_POLICY == "send":
                    out.append(Deal(sub.id, p, size_note="size could not be verified"))
        if config.SIZE_UNKNOWN_POLICY == "send":
            out.extend(Deal(sub.id, p, size_note="size could not be verified") for p in rest)
        return out

    def run_all(self, dry_run: bool = False, progress=None) -> dict[int, list[Deal]]:
        out = {}
        for sub in self.store.list_subscriptions(active_only=True):
            try:
                out[sub.id] = self.run_subscription(sub, dry_run=dry_run, progress=progress)
            except Exception:
                log.exception("subscription %s failed", sub.id)
        return out
