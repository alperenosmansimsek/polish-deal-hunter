"""Command line interface:  python -m dealhunter <command>"""
from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler

from . import config


def _setup_logging(verbose: bool):
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = RotatingFileHandler(config.LOG_DIR / "dealhunter.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(fh)
    if verbose:
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        root.addHandler(sh)
    for noisy in ("asyncio", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _progress(i, n, r):
    mark = "✓" if r.ok else "✗"
    print(f"  [{i:>3}/{n}] {mark} {r.site.domain:<28} {r.note}", flush=True)


def cmd_new(args, store):
    from .wizard import Wizard
    w = Wizard()
    print(w.start())
    while True:
        try:
            text = input("> ")
        except EOFError:
            return
        reply, done = w.answer(text)
        print(reply)
        if done:
            if w.subscription:
                sid = store.add_subscription(w.subscription)
                print(f"(abonelik #{sid} kaydedildi — ilk taramayı başlatmak için: python -m dealhunter run --sub {sid})")
            return


def cmd_add(args, store):
    from .models import Subscription
    from .normalize import parse_colors, parse_genders, parse_price_range, parse_sizes
    from .text import split_list
    lo, hi = parse_price_range(args.price or "hepsi")
    s = Subscription(keyword=args.keyword, brands=split_list(args.brands or ""), genders=parse_genders(args.genders or "hepsi"),
                     sizes=parse_sizes(args.sizes or "hepsi"), colors=parse_colors(args.colors or "hepsi"),
                     price_min=lo, price_max=hi, name=args.name or "",
                     categories=split_list(args.categories or ""), chat_ref=args.chat_ref)
    sid = store.add_subscription(s)
    print(f"abonelik #{sid}: {s.title()}")
    print(f"  marka={s.brands or 'hepsi'} cinsiyet={s.genders or 'hepsi'} beden={s.sizes or 'hepsi'} renk={s.colors or 'hepsi'} fiyat={lo}-{hi}")


def cmd_list(args, store):
    subs = store.list_subscriptions()
    if not subs:
        print("Abonelik yok. Oluştur: python -m dealhunter new")
    for s in subs:
        flag = "aktif" if s.active else "durduruldu"
        print(f"#{s.id:<3} [{flag}] {s.title()}  | marka={s.brands or 'hepsi'} cinsiyet={s.genders or 'hepsi'} "
              f"beden={s.sizes or 'hepsi'} renk={s.colors or 'hepsi'} fiyat={s.price_min}-{s.price_max} "
              f"| gönderilen={store.seen_count(s.id)}")


def cmd_delete(args, store):
    store.delete_subscription(args.id)
    print(f"#{args.id} silindi")


def cmd_pause(args, store, active=False):
    s = store.get_subscription(args.id)
    if not s:
        sys.exit(f"#{args.id} bulunamadı")
    s.active = active
    store.update_subscription(s)
    print(f"#{s.id} {'aktif' if active else 'durduruldu'}")


def _engine(args, store, console=True):
    from .engine import Engine
    from .notifier import default_notifier
    use_browser = False if getattr(args, "no_browser", False) else None
    return Engine(store, default_notifier(console=console), use_browser=use_browser)


def cmd_ci(args, store):
    """One unattended run (GitHub Actions): sync subscriptions from files, scan, post to Telegram."""
    import json
    import os
    import time

    from .engine import Engine
    from .notifier import JsonlNotifier, MultiNotifier
    from .subsync import sync
    from .telegram import TelegramNotifier

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token and not args.dry_run:
        print("TELEGRAM_BOT_TOKEN tanımlı değil.", file=sys.stderr)
        sys.exit(2)
    if config.SEED_FILE.exists():
        n = store.seed_site_states(json.loads(config.SEED_FILE.read_text(encoding="utf-8")))
        if n:
            print(f"{n} site için kayıtlı arama adresi yüklendi")
    subs = [s for s in sync(store, config.SUBSCRIPTIONS_DIR) if s.active]
    if args.sub:
        subs = [s for s in subs if s.chat_ref == args.sub]
    print(f"{len(subs)} abonelik taranacak")
    notifier = MultiNotifier(JsonlNotifier(), *([TelegramNotifier(token)] if token and not args.dry_run else []))
    eng = Engine(store, notifier, use_browser=False if args.no_browser else None)
    failed = 0
    try:
        for s in subs:
            t0 = time.time()
            print(f"\n▶ #{s.id} {s.title()}  ->  {s.chat_ref}", flush=True)
            try:
                deals = eng.run_subscription(s, dry_run=args.dry_run, progress=_progress)
            except Exception as e:   # one broken subscription must not stop the others
                logging.exception("subscription %s crashed", s.chat_ref)
                print(f"  HATA: {e}")
                failed += 1
                continue
            res = getattr(eng, "last_results", [])
            ok = sum(1 for r in res if r.ok)
            print(f"■ {ok}/{len(res)} site, {sum(len(r.products) for r in res)} ürün, {len(deals)} {'bulundu (dry-run)' if args.dry_run else 'gönderildi'}, "
                  f"{time.time() - t0:.0f} sn", flush=True)
    finally:
        eng.close()
        store.prune()
        store.checkpoint()
    if failed and failed == len(subs):
        sys.exit(1)


def cmd_export_seed(args, store):
    """Write discovered search URLs to dealhunter/seed_site_state.json (shipped to CI)."""
    import json
    keep = ("domain", "mode", "search_template", "last_error", "discover_failed_at")
    rows = [{k: r.get(k) for k in keep} for r in store.all_site_states()
            if r.get("search_template") or r.get("discover_failed_at")]
    rows.sort(key=lambda r: r["domain"])
    config.SEED_FILE.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(rows)} site -> {config.SEED_FILE}")


def cmd_export_vocab(args, store):
    """Write worker/src/vocab.json: the words the Telegram wizard accepts (generated from normalize.py)."""
    import json
    from pathlib import Path

    from .wizard import vocab
    out = Path(config.SUBSCRIPTIONS_DIR).parent / "worker" / "src" / "vocab.json"
    out.write_text(json.dumps(vocab(), ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"-> {out}")


def cmd_run(args, store):
    eng = _engine(args, store)
    try:
        subs = [store.get_subscription(args.sub)] if args.sub else store.list_subscriptions(active_only=True)
        subs = [s for s in subs if s]
        if not subs:
            print("Çalıştırılacak abonelik yok.")
            return
        for s in subs:
            print(f"\n▶ #{s.id} {s.title()}")
            deals = eng.run_subscription(s, dry_run=args.dry_run, progress=_progress)
            res = getattr(eng, "last_results", [])
            ok = sum(1 for r in res if r.ok)
            print(f"■ #{s.id}: {ok}/{len(res)} site çalıştı, {sum(len(r.products) for r in res)} ürün okundu, "
                  f"{len(deals)} yeni eşleşme{' (dry-run, kaydedilmedi)' if args.dry_run else ''}")
            if getattr(eng, "last_baseline", 0):
                print(f"  ilk tarama: en iyi {len(deals)} ürün gönderildi, kalan {eng.last_baseline} ürün 'görüldü' sayıldı "
                      f"(bundan sonra sadece yeni ilanlar gelir; ayar: DEALHUNTER_FIRST_RUN_MAX)")
    finally:
        eng.close()


def cmd_schedule(args, store):
    from .scheduler import run_forever

    def job():
        eng = _engine(args, store, console=not args.quiet)
        try:
            eng.run_all(progress=None if args.quiet else _progress)
        finally:
            eng.close()

    times = [t.strip() for t in args.times.split(",")] if args.times else None
    run_forever(job, times=times, run_now=args.now)


def cmd_sites(args, store):
    from .sites import load_sites
    states = {s["domain"]: s for s in store.all_site_states()}
    sites = load_sites()
    ok = 0
    for site in sites:
        st = states.get(site.key, {})
        tpl = site.search or st.get("search_template") or "-"
        status = "OK " if st.get("last_ok") and not st.get("fail_count") else ("ERR" if st.get("fail_count") else "?  ")
        ok += status == "OK "
        if args.failed and status == "OK ":
            continue
        print(f"{status} {site.domain:<28} mode={st.get('mode') or '-':<8} n={st.get('last_count') or '-':<4} "
              f"{tpl[:70]}  {('! ' + st['last_error'][:80]) if st.get('last_error') else ''}")
    print(f"\n{ok}/{len(sites)} site son taramada çalıştı")


def cmd_discover(args, store):
    from concurrent.futures import ThreadPoolExecutor
    eng = _engine(args, store)
    try:
        sites = [s for s in eng.sites if s.enabled and (not args.domain or args.domain in s.domain)]
        if not args.force:
            sites = [s for s in sites if not s.search and not store.site_state(s.key).get("search_template")]
        print(f"{len(sites)} site için arama adresi aranıyor...")

        def one(site):
            if args.force:
                store.set_site_state(site.key, search_template=None)
            tpl, how = eng.search_template(site, force=True)
            return site, tpl, how

        from concurrent.futures import as_completed
        with ThreadPoolExecutor(max_workers=config.HTTP_WORKERS) as pool:
            futs = [pool.submit(one, s) for s in sites]
            for i, f in enumerate(as_completed(futs), 1):
                site, tpl, how = f.result()
                print(f"  [{i:>3}/{len(sites)}] {'✓' if tpl else '✗'} {site.domain:<28} {tpl or how}", flush=True)
    finally:
        eng.close()


def cmd_test_site(args, store):
    from .filters import check
    from .models import Subscription
    from .sites import Site, fill_template, load_sites
    eng = _engine(args, store)
    try:
        site = next((s for s in load_sites() if s.domain == args.domain), None) or Site(domain=args.domain, cats=["fashion"])
        tpl, how = eng.search_template(site)
        print(f"search template: {tpl} ({how})")
        if not tpl:
            return
        url = fill_template(tpl.split("||")[0].strip(), args.query)
        page, prods = eng.fetch_products(site, url)
        print(f"GET {url} -> {page.status} mode={page.mode} blocked={page.blocked} bytes={len(page.html)} {page.error or ''}")
        sub = Subscription(keyword=args.query)
        print(f"{len(prods)} ürün bulundu:")
        for p in prods[: args.limit]:
            p.site = site.domain
            v = check(p, sub)
            print(f"  {'✓' if v.ok else '·'} {p.price!s:>9} zł {('(eski ' + str(p.old_price) + ')') if p.old_price else '':<14} "
                  f"{p.title[:70]:<70} {p.url[:80]}")
    finally:
        eng.close()


def cmd_browser_login(args, store):
    from .fetcher import BrowserFetcher
    b = BrowserFetcher(headless=False)
    try:
        b.interactive(args.url if args.url.startswith("http") else f"https://{args.url}")
    finally:
        b.close()


def cmd_reset_seen(args, store):
    store.conn.execute("DELETE FROM seen WHERE sub_id=?", (args.id,))
    store.conn.commit()
    print(f"#{args.id} için gönderilmiş ürün geçmişi temizlendi")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="dealhunter", description="Polonya e-ticaret indirim avcısı")
    ap.add_argument("-v", "--verbose", action="store_true")
    sp = ap.add_subparsers(dest="cmd", required=True)

    sp.add_parser("new", help="interaktif sihirbazla yeni abonelik (bot) oluştur")
    a = sp.add_parser("add", help="tek komutla abonelik ekle")
    a.add_argument("keyword")
    a.add_argument("--brands", help="Nike, Adidas")
    a.add_argument("--genders", help="meskie, unisex")
    a.add_argument("--sizes", help="M, L  veya  43, 44")
    a.add_argument("--colors", help="czarny, niebieski")
    a.add_argument("--price", help="200  |  100-300  |  hepsi")
    a.add_argument("--categories", help="site grupları (opsiyonel): sport, fashion, electronics ...")
    a.add_argument("--name")
    a.add_argument("--chat-ref", help="Telegram chat/topic id (bot entegrasyonu için)")
    sp.add_parser("list", help="abonelikleri listele")
    d = sp.add_parser("delete"); d.add_argument("id", type=int)
    p = sp.add_parser("pause"); p.add_argument("id", type=int)
    r = sp.add_parser("resume"); r.add_argument("id", type=int)
    rs = sp.add_parser("reset-seen", help="aboneliğin 'gönderildi' geçmişini sil"); rs.add_argument("id", type=int)

    run = sp.add_parser("run", help="şimdi tara")
    run.add_argument("--sub", type=int, help="sadece bu abonelik")
    run.add_argument("--dry-run", action="store_true", help="gönderme / kaydetme, sadece göster")
    run.add_argument("--no-browser", action="store_true", help="Chrome kullanma (sadece HTTP)")

    ci = sp.add_parser("ci", help="GitHub Actions: abonelik dosyalarını oku, tara, Telegram'a gönder")
    ci.add_argument("--sub", default="", help="sadece bu chat_ref (örn -100123:42)")
    ci.add_argument("--dry-run", action="store_true", help="gönderme / kaydetme")
    ci.add_argument("--no-browser", action="store_true")
    sp.add_parser("export-seed", help="bulunan arama adreslerini seed_site_state.json'a yaz")
    sp.add_parser("export-vocab", help="Telegram sihirbazının sözlüğünü worker/src/vocab.json'a yaz")

    sc = sp.add_parser("schedule", help="sürekli çalış: her gün belirli saatlerde tara")
    sc.add_argument("--times", help="örn 08:00,14:00,20:00 (varsayılan config.RUN_TIMES)")
    sc.add_argument("--now", action="store_true", help="başlarken bir kez hemen tara")
    sc.add_argument("--quiet", action="store_true")
    sc.add_argument("--no-browser", action="store_true")

    st = sp.add_parser("sites", help="site durum raporu"); st.add_argument("--failed", action="store_true")
    dc = sp.add_parser("discover", help="sitelerin arama adreslerini önceden bul")
    dc.add_argument("--domain"); dc.add_argument("--force", action="store_true"); dc.add_argument("--no-browser", action="store_true")
    ts = sp.add_parser("test-site", help="tek siteyi dene")
    ts.add_argument("domain"); ts.add_argument("query"); ts.add_argument("--limit", type=int, default=25)
    ts.add_argument("--no-browser", action="store_true")
    bl = sp.add_parser("browser-login", help="CAPTCHA'yı bir kez elle geçmek için görünür Chrome aç"); bl.add_argument("url")

    args = ap.parse_args(argv)
    _setup_logging(args.verbose)
    from .store import Store
    store = Store()
    try:
        handlers = {"new": cmd_new, "add": cmd_add, "list": cmd_list, "delete": cmd_delete,
                    "pause": lambda a, s: cmd_pause(a, s, False), "resume": lambda a, s: cmd_pause(a, s, True),
                    "run": cmd_run, "schedule": cmd_schedule, "sites": cmd_sites, "discover": cmd_discover,
                    "test-site": cmd_test_site, "browser-login": cmd_browser_login, "reset-seen": cmd_reset_seen,
                    "ci": cmd_ci, "export-seed": cmd_export_seed, "export-vocab": cmd_export_vocab}
        handlers[args.cmd](args, store)
    finally:
        store.close()


if __name__ == "__main__":
    main()
