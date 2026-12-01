import pytest

from dealhunter.extract import extract_products, extract_sizes
from dealhunter.filters import check
from dealhunter.models import Product, Subscription
from dealhunter.normalize import (brand_matches, color_matches, detect_colors, gender_matches, parse_colors,
                                  parse_genders, parse_price_range, parse_sizes, resolve_keyword, sizes_match)
from dealhunter.prices import find_prices, parse_number
from dealhunter.scheduler import next_run
from dealhunter.store import Store, canonical_url
from dealhunter.text import fold
from dealhunter.wizard import Wizard


# ------------------------------------------------------------------ prices
@pytest.mark.parametrize("s,v", [("1 299,99", 1299.99), ("1.299,00", 1299.0), ("49", 49.0), ("1299.99", 1299.99),
                                 ("1,299.99", 1299.99), ("24,9", 24.9)])
def test_parse_number(s, v):
    assert parse_number(s) == v


def test_find_prices():
    assert find_prices("Cena: 1 299,99 zł, wcześniej 1 599 zł") == [1299.99, 1599.0]
    assert find_prices("PLN 120.00") == [120.0]
    assert find_prices("brak ceny") == []


# --------------------------------------------------------------- normalize
def test_keyword_resolution():
    k = resolve_keyword("kurtka")
    assert k["canonical"] == "kurtka" and "sport" in k["cats"]
    assert resolve_keyword("mont")["canonical"] == "kurtka"
    assert resolve_keyword("ayakkabı")["canonical"] == "buty"
    unknown = resolve_keyword("ekspres do kawy")
    assert unknown["canonical"] is None and unknown["query"] == "ekspres do kawy"


def test_genders():
    assert parse_genders("meskie, unisex") == ["male", "unisex"]
    assert parse_genders("hepsi") == []
    assert parse_genders("kadın") == ["female"]
    assert gender_matches(["male"], fold("Kurtka męska The North Face"))
    assert not gender_matches(["male"], fold("Kurtka damska zimowa"))
    assert gender_matches(["male"], fold("Kurtka zimowa"))           # unknown -> keep
    assert gender_matches(["male", "unisex"], fold("Kurtka unisex"))
    assert not gender_matches(["male"], fold("Kurtka dziecięca Reima"))
    assert not gender_matches(["male"], fold("Women's Nuptse jacket"))


def test_colors():
    assert parse_colors("czarny, czerwony") == ["black", "red"]
    assert parse_colors("siyah") == ["black"]
    assert detect_colors(fold("Kurtka czarna pikowana")) == {"black"}
    assert detect_colors(fold("Kurtka bez kaptura")) == set()          # 'bez' = without, not beige
    assert "beige" in detect_colors(fold("Płaszcz beżowy"))
    assert color_matches(["black"], fold("Kurtka zimowa"))              # unknown -> keep
    assert not color_matches(["black"], fold("Kurtka zielona"))


def test_sizes():
    assert parse_sizes("M, L") == ["M", "L"]
    assert parse_sizes("43, 44") == ["43", "44"]
    assert parse_sizes("XXL") == ["2XL"]
    assert sizes_match(["43"], ["42", "43 1/3"]) is True
    assert sizes_match(["M"], ["S", "L"]) is False
    assert sizes_match(["M"], None) is None
    assert sizes_match(["M"], ["S/M"]) is True


def test_price_range():
    assert parse_price_range("max 200") == (None, 200)
    assert parse_price_range("100-300 zł") == (100, 300)
    assert parse_price_range("hepsi") == (None, None)
    assert parse_price_range("en az 150") == (150, None)


def test_brands():
    assert brand_matches(["The North Face"], None, fold("Kurtka TNF Nuptse"))
    assert brand_matches(["Helly Hansen"], "Helly-Hansen", "")
    assert not brand_matches(["Columbia"], "Nike", fold("Nike kurtka"))
    assert brand_matches([], None, "anything")


# ----------------------------------------------------------------- filters
def _p(title, price, **kw):
    return Product(url=kw.pop("url", "https://shop.pl/p/" + fold(title).replace(" ", "-")), title=title, price=price, site="shop.pl", **kw)


def test_filter_pipeline():
    sub = Subscription(keyword="kurtka", brands=["The North Face", "Columbia"], genders=["male", "unisex"],
                       sizes=["M", "L"], price_max=900)
    assert check(_p("Kurtka puchowa męska The North Face Diablo", 799), sub).ok
    assert check(_p("Kurtka puchowa męska The North Face Diablo", 1200), sub).reason == "too expensive"
    assert check(_p("Buty The North Face męskie", 400), sub).reason == "not relevant"
    assert check(_p("Kurtka męska Nike", 400), sub).reason == "brand"
    assert check(_p("Kurtka damska Columbia", 400), sub).reason == "gender"
    v = check(_p("Kurtka Columbia męska", 400), sub)
    assert v.ok and v.size_unknown
    assert check(_p("Kurtka Columbia męska", 400, sizes=["S", "XL"]), sub).reason == "size"
    assert check(_p("Kurtka Columbia męska rozmiar M", 400), sub).ok


# ----------------------------------------------------------------- extract
LISTING = """
<html><body><header><a href="/koszyk">Koszyk</a></header>
<ul class="grid">
 <li class="tile"><a href="/p/kurtka-a-1"><img src="/a.jpg" alt="foto"><h3>Kurtka zimowa męska Alpha</h3></a>
   <div class="prices"><span class="price">299,99 zł</span><del>399,99 zł</del></div>
   <div class="omnibus">Najniższa cena z 30 dni: 279,99 zł</div></li>
 <li class="tile"><a href="/p/kurtka-b-2"><img src="/b.jpg" alt="foto"><h3>Kurtka damska Beta</h3></a>
   <div class="prices"><span class="price">1 199 zł</span></div></li>
 <li class="tile"><a href="/p/kurtka-c-3"><img src="/c.jpg" alt="foto"><h3>Kurtka Gamma czarna</h3></a>
   <div class="prices"><span class="price">89<!-- -->,90 zł</span></div><span>Dostawa od 9,99 zł</span></li>
</ul>
<footer><a href="/regulamin">Regulamin</a> Darmowa wysyłka od 199 zł</footer>
</body></html>"""


def test_extract_cards():
    ps = extract_products(LISTING, "https://shop.pl/szukaj?q=kurtka")
    by_title = {p.title: p for p in ps}
    assert len(ps) == 3
    a = by_title["Kurtka zimowa męska Alpha"]
    assert a.price == 299.99 and a.old_price == 399.99 and a.url == "https://shop.pl/p/kurtka-a-1"
    assert a.image == "https://shop.pl/a.jpg"
    assert by_title["Kurtka damska Beta"].price == 1199
    assert by_title["Kurtka Gamma czarna"].price == 89.90


def test_extract_jsonld():
    html = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"ItemList",
    "itemListElement":[{"@type":"ListItem","position":1,"item":{"@type":"Product","name":"Kurtka X","url":"/p/x",
    "brand":{"@type":"Brand","name":"Columbia"},"offers":{"@type":"Offer","price":"499.00","priceCurrency":"PLN"}}},
    {"@type":"ListItem","position":2,"item":{"@type":"Product","name":"Kurtka Y","url":"/p/y","offers":{"@type":"Offer","price":399,"priceCurrency":"PLN"}}},
    {"@type":"ListItem","position":3,"item":{"@type":"Product","name":"Kurtka Z","url":"/p/z","offers":{"@type":"Offer","price":299,"priceCurrency":"PLN"}}}
    ]}</script></head><body></body></html>"""
    ps = extract_products(html, "https://shop.pl/")
    x = next(p for p in ps if p.title == "Kurtka X")
    assert x.price == 499 and x.brand == "Columbia" and x.url == "https://shop.pl/p/x"


def test_extract_sizes_html():
    html = """<html><body><div class="size-picker">
      <button>S</button><button class="size--disabled">M</button><button>L</button><button disabled>XL</button>
    </div></body></html>"""
    avail, allsz = extract_sizes(html)
    assert avail == ["S", "L"] and set(allsz) == {"S", "M", "L", "XL"}


# ------------------------------------------------------------------- store
def test_canonical_url():
    assert canonical_url("https://www.shop.pl/p/1?utm_source=x&color=red") == "shop.pl/p/1?color=red"
    assert canonical_url("https://www.amazon.pl/Kurtka/dp/B005F2OXIS/ref=sr_1_6?dib=abc") == "amazon.pl/dp/B005F2OXIS"
    assert canonical_url("https://www.amazon.pl/sspa/click?spc=zzz&url=%2Fdp%2FB0ABCDEFGH%2Fref%3Dx") == "amazon.pl/dp/B0ABCDEFGH"


def test_store_dedupe(tmp_path):
    st = Store(tmp_path / "t.db")
    sid = st.add_subscription(Subscription(keyword="kurtka"))
    p = _p("Kurtka A", 100)
    assert st.seen_lookup(sid, p) is None
    st.record_sent(sid, p)
    assert st.seen_lookup(sid, p) is not None
    same_with_tracking = _p("Kurtka A", 100, url=p.url + "?utm_source=newsletter")
    assert st.seen_lookup(sid, same_with_tracking) is not None
    st.close()


# ------------------------------------------------------------------ wizard
def test_wizard_flow():
    w = Wizard()
    assert "What product" in w.start()
    for msg in ["kurtka", "The North Face, Helly Hansen, Columbia", "meskie, unisex", "M, L", "czarny", "max 900"]:
        reply, done = w.answer(msg)
        assert not done
    reply, done = w.answer("evet")
    assert done
    s = w.subscription
    assert s.brands == ["The North Face", "Helly Hansen", "Columbia"]
    assert s.genders == ["male", "unisex"] and s.sizes == ["M", "L"] and s.colors == ["black"] and s.price_max == 900


def test_next_run():
    from datetime import datetime
    assert next_run(datetime(2026, 1, 1, 9, 0), ["08:00", "14:00", "20:00"]) == datetime(2026, 1, 1, 14, 0)
    assert next_run(datetime(2026, 1, 1, 21, 0), ["08:00", "14:00", "20:00"]) == datetime(2026, 1, 2, 8, 0)


def test_title_cleanup():
    html = """<html><body><div class="list">""" + "".join(
        f"""<div class="tile"><a href="/p/{i}"><span class="product-title">Kurtka puchowa męska Model {i} opinie (13{i}) 99</span></a>
        <div class="price-title">Cena początkowa</div><span class="price">59{i},00 zł</span></div>""" for i in range(3)) + "</div></body></html>"
    ps = extract_products(html, "https://shop.pl/szukaj?q=kurtka")
    assert sorted(p.title for p in ps) == [f"Kurtka puchowa męska Model {i}" for i in range(3)]
    assert sorted(p.price for p in ps) == [590, 591, 592]


@pytest.mark.parametrize("title,sizes", [
    ("Kurtka Męska The North Face NF0A88XUJK3 R. XXL", ["2XL"]), ("Kurtka TNF r.XXL", ["2XL"]),
    ("Kurtka Helly Hansen rozmiar 4 XL", ["4XL"]), ("XXL Męska kurtka zimowa", ["2XL"]),
    ("Kurtka robocza Magni 71303-990 - S", ["S"]), ("Kurtka męska rozmiar M/L", ["M", "L"]),
    ("Buty rozmiar 43 1/3", ["43.33"]), ("Buty Nike Air Max 90", None), ("Kurtka oversize męska", None),
])
def test_sizes_in_titles(title, sizes):
    from dealhunter.normalize import detect_sizes_in_text
    assert detect_sizes_in_text(fold(title)) == sizes


def test_split_price_and_installment():
    card = """<li class="t"><a href="/p/{i}"><h3>Kurtka Model {i}</h3>
      <div><strong>1 099</strong><span>,</span><span>9{i}&nbsp;zł</span></div>
      <button><span><strong>219,98 zł</strong> × 5 rat 0%</span></button></a></li>"""
    html = "<html><body><ul>" + "".join(card.replace("{i}", str(i)) for i in range(3)) + "</ul></body></html>"
    ps = extract_products(html, "https://shop.pl/s?q=kurtka")
    assert sorted(p.price for p in ps) == [1099.90, 1099.91, 1099.92]


def test_engine_first_run_cap_and_no_repeats(tmp_path, monkeypatch):
    from dealhunter import config
    from dealhunter.engine import Engine, SiteResult
    from dealhunter.notifier import Notifier
    from dealhunter.sites import Site

    class Collect(Notifier):
        def __init__(self):
            self.got = []

        def send(self, sub, deals):
            self.got.append([d.product.url for d in deals])
            return deals

    site = Site(domain="shop.pl", cats=["fashion"], search="https://shop.pl/s?q={q}")
    stock = [_p(f"Kurtka męska Columbia {i}", 100 + i) for i in range(10)]

    def fake_scan(self, s, queries):
        return SiteResult(site=s, products=[Product(**{**p.__dict__}) for p in stock], ok=True, mode="http")

    monkeypatch.setattr(Engine, "scan_site", fake_scan)
    monkeypatch.setattr(config, "FIRST_RUN_MAX", 3)
    st = Store(tmp_path / "e.db")
    sid = st.add_subscription(Subscription(keyword="kurtka", brands=["Columbia"]))
    sub = st.get_subscription(sid)
    n = Collect()
    eng = Engine(st, n, sites=[site], use_browser=False)
    assert len(eng.run_subscription(sub)) == 3            # first run: best 3, other 7 remembered silently
    assert eng.run_subscription(sub) == []                # nothing new -> nothing sent
    stock.append(_p("Kurtka męska Columbia NEW", 150))
    new = eng.run_subscription(sub)
    assert [d.product.title for d in new] == ["Kurtka męska Columbia NEW"]
    assert len(n.got) == 2
    st.close()


def test_vest_and_youth_excluded():
    sub = Subscription(keyword="kurtka", genders=["male", "unisex"])
    assert check(_p("The North Face ACONCAGUA - Kamizelka", 300), sub).reason == "not relevant"
    assert check(_p("Columbia Youth Unisex Pike Lake II Hooded Jacket", 300), sub).reason == "gender"
    assert resolve_keyword("yelek")["canonical"] == "kamizelka"


def test_number_in_title_not_glued_to_price():
    card = """<li><div><a href="/p/{i}"><h4>Kurteczki przejściowe 86</h4></a><p>6{i} zł</p></div></li>"""
    html = "<html><body><ul>" + "".join(card.replace("{i}", str(i)) for i in range(3)) + "</ul></body></html>"
    assert sorted(p.price for p in extract_products(html, "https://shop.pl/s?q=kurtka")) == [60, 61, 62]


# ---------------------------------------------------------------- telegram / github integration
def _write_sub(d, ref, answers, active=True):
    import json
    (d / (ref.replace(":", "_") + ".json")).write_text(json.dumps({"id": ref, "title": "t", "answers": answers,
                                                                    "active": active}), encoding="utf-8")


def test_subsync_files_to_store(tmp_path):
    from dealhunter.subsync import sync
    d = tmp_path / "subs"; d.mkdir()
    ans = {"keyword": "kurtka", "brands": "The North Face, Columbia", "genders": "meskie, unisex",
           "sizes": "M, L", "colors": "hepsi", "price": "max 900"}
    _write_sub(d, "-100123:77", ans)
    (d / "broken.json").write_text("{nope", encoding="utf-8")
    st = Store(tmp_path / "s.db")
    [s] = sync(st, d)
    assert (s.keyword, s.brands, s.genders, s.sizes, s.colors, s.price_max) == \
        ("kurtka", ["The North Face", "Columbia"], ["male", "unisex"], ["M", "L"], [], 900)
    st.record_sent(s.id, _p("Kurtka A", 100))
    _write_sub(d, "-100123:77", {**ans, "price": "max 500"}, active=False)     # edited + paused
    [s2] = sync(st, d)
    assert s2.id == s.id and s2.price_max == 500 and not s2.active
    assert st.seen_count(s.id) == 1                                              # history kept
    (d / "-100123_77.json").unlink()
    assert sync(st, d) == [] and st.list_subscriptions() == []                   # /sil
    st.close()


class _FakeTg:
    def __init__(self, fail_photo=False, fatal_after=None):
        self.calls, self.fail_photo, self.fatal_after = [], fail_photo, fatal_after

    def call_retrying(self, method, **p):
        from dealhunter.telegram import TelegramError
        self.calls.append((method, p))
        if self.fatal_after is not None and len(self.calls) > self.fatal_after:
            raise TelegramError("Bad Request: message thread not found", 400)
        if method == "sendPhoto" and self.fail_photo:
            raise TelegramError("Bad Request: wrong file identifier/HTTP URL specified", 400)
        return {"message_id": 1}


def test_telegram_notifier():
    from dealhunter.models import Deal
    from dealhunter.telegram import TelegramNotifier
    sub = Subscription(keyword="kurtka", chat_ref="-100123:77", id=1)
    deals = [Deal(1, _p(f"Kurtka {i}", 100 + i, image="https://img/x.jpg")) for i in range(3)]
    fake = _FakeTg(fail_photo=True)
    out = TelegramNotifier("T", client=fake, gap=0).send(sub, deals)
    assert len(out) == 3
    assert [m for m, _ in fake.calls] == ["sendPhoto", "sendMessage"] * 3          # photo failed -> text
    assert fake.calls[1][1]["chat_id"] == "-100123" and fake.calls[1][1]["message_thread_id"] == 77
    assert "View product" in fake.calls[1][1]["text"] and deals[0].product.url in fake.calls[1][1]["text"]
    fake = _FakeTg(fatal_after=1)                                                  # topic deleted after 1st
    out = TelegramNotifier("T", client=fake, gap=0).send(sub, deals)
    assert len(out) == 1 and len(fake.calls) == 2                                  # stopped, rest retried later


def test_worker_vocab_is_up_to_date():
    import json
    from pathlib import Path
    from dealhunter.wizard import vocab
    f = Path(__file__).resolve().parent.parent / "worker" / "src" / "vocab.json"
    assert json.loads(f.read_text(encoding="utf-8")) == json.loads(json.dumps(vocab())), \
        "run: python -m dealhunter export-vocab"
