"""Conversation flow for creating a subscription ("Yeni sohbet").

Transport independent: a Telegram handler (or the CLI) just does
    w = Wizard(); send(w.start())
    on each user message: reply, done = w.answer(text); send(reply); if done: store.add_subscription(w.subscription)
"""
from __future__ import annotations

from .models import Subscription
from .normalize import parse_colors, parse_genders, parse_price_range, parse_sizes, resolve_keyword
from .text import is_all, split_list

POPULAR_BRANDS = {
    "kurtka": ["The North Face", "Helly Hansen", "Columbia", "Jack Wolfskin", "Patagonia", "Salomon", "Mammut", "Regatta", "4F", "Nike", "Adidas", "Tommy Hilfiger"],
    "buty": ["Nike", "Adidas", "New Balance", "Puma", "Salomon", "Asics", "Vans", "Converse", "Timberland", "Dr. Martens", "Reebok", "On"],
    "plecak": ["The North Face", "Osprey", "Deuter", "Herschel", "Fjällräven", "Eastpak", "Nike", "Adidas"],
    "bluza": ["Nike", "Adidas", "The North Face", "Tommy Hilfiger", "Champion", "Carhartt", "Puma"],
    "laptop": ["Lenovo", "HP", "Dell", "Asus", "Acer", "Apple", "MSI"],
    "telefon": ["Apple", "Samsung", "Xiaomi", "Google", "Motorola", "OnePlus"],
    "sluchawki": ["Sony", "Apple", "JBL", "Bose", "Samsung", "Sennheiser"],
}

def vocab() -> dict:
    """Words the Telegram wizard (worker/src/index.js) validates answers against.
    Generated into worker/src/vocab.json by `python -m dealhunter export-vocab`."""
    from .normalize import COLORS, GENDER_INPUT, PRODUCT_ALIASES, PRODUCT_TYPES
    from .text import ALL_WORDS
    return {
        "all_words": sorted(ALL_WORDS),
        "genders": GENDER_INPUT,
        "colors": COLORS,
        "products": {**{k: k for k in PRODUCT_TYPES}, **PRODUCT_ALIASES},
        "popular_brands": POPULAR_BRANDS,
    }


STEPS = ["keyword", "brands", "genders", "sizes", "colors", "price", "confirm"]


class Wizard:
    def __init__(self):
        self.step = 0
        self.data: dict = {}
        self.subscription: Subscription | None = None

    def start(self) -> str:
        self.step = 0
        return "1️⃣ Hangi ürünü arıyorsun? (Örn: kurtka, buty, plecak)"

    def _brand_question(self) -> str:
        canon = resolve_keyword(self.data["keyword"]).get("canonical")
        sugg = POPULAR_BRANDS.get(canon or "", [])
        q = "2️⃣ Markalar neler? (Virgülle ayırabilirsin, örn: Nike, Adidas, Salomon veya hepsi)"
        if sugg:
            q += "\nPopüler markalar:\n" + "\n".join(f"• {b}" for b in sugg)
        return q

    def answer(self, text: str) -> tuple[str, bool]:
        text = (text or "").strip()
        step = STEPS[self.step]
        if step == "keyword":
            if not text or is_all(text):
                return "Lütfen bir ürün yaz (örn: kurtka).", False
            self.data["keyword"] = text
            self.step += 1
            return self._brand_question(), False
        if step == "brands":
            self.data["brands"] = [] if is_all(text) else split_list(text)
            self.step += 1
            return "3️⃣ Cinsiyet/Kategori nedir? (Örn: meskie, damskie, unisex veya hepsi)", False
        if step == "genders":
            g = parse_genders(text)
            if not g and not is_all(text):
                return "Anlayamadım. meskie / damskie / unisex / dzieciece veya hepsi yaz.", False
            self.data["genders"] = g
            self.step += 1
            return "4️⃣ Beden / Numara nedir? (Örn: M, L veya 43, 44 ya da hepsi)", False
        if step == "sizes":
            self.data["sizes"] = parse_sizes(text)
            self.step += 1
            return "5️⃣ Renk nedir? (Örn: czarny, czerwony veya hepsi)", False
        if step == "colors":
            c = parse_colors(text)
            if not c and not is_all(text):
                return "Rengi tanıyamadım. Örn: czarny, biały, niebieski, zielony… veya hepsi.", False
            self.data["colors"] = c
            self.step += 1
            return "6️⃣ Fiyat aralığı? (Örn: max 200, 100-300 veya hepsi)", False
        if step == "price":
            lo, hi = parse_price_range(text)
            if lo is None and hi is None and not is_all(text):
                return "Fiyatı anlayamadım. Örn: 200 (en fazla), 100-300 veya hepsi.", False
            self.data["price_min"], self.data["price_max"] = lo, hi
            self.subscription = Subscription(
                keyword=self.data["keyword"], brands=self.data["brands"], genders=self.data["genders"],
                sizes=self.data["sizes"], colors=self.data["colors"], price_min=lo, price_max=hi)
            self.step += 1
            return self.summary() + "\n\n✅ Onaylıyor musun? (evet / hayır)", False
        if step == "confirm":
            if text.lower() in ("evet", "e", "yes", "y", "tak", "ok", "tamam"):
                return f"🤖 Bot oluşturuldu: {self.subscription.title()}\nGünde birkaç kez taranacak, yeni ürünler buraya gelecek.", True
            self.subscription = None
            return "İptal edildi. Baştan başlamak için /yeni yaz.", True
        return "", True

    def summary(self) -> str:
        s = self.subscription
        def show(v):
            return ", ".join(v) if v else "hepsi"
        price = "hepsi"
        if s.price_min is not None and s.price_max is not None:
            price = f"{s.price_min:g}–{s.price_max:g} zł"
        elif s.price_max is not None:
            price = f"en fazla {s.price_max:g} zł"
        elif s.price_min is not None:
            price = f"en az {s.price_min:g} zł"
        return (f"📋 Özet\nÜrün: {s.keyword}\nMarka: {show(s.brands)}\nCinsiyet: {show(s.genders)}\n"
                f"Beden: {show(s.sizes)}\nRenk: {show(s.colors)}\nFiyat: {price}")
