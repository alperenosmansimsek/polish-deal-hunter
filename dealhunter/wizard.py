"""Conversation flow for creating a subscription ("new chat").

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
        return "1️⃣ What product are you looking for? (e.g. kurtka, buty, plecak)"

    def _brand_question(self) -> str:
        canon = resolve_keyword(self.data["keyword"]).get("canonical")
        sugg = POPULAR_BRANDS.get(canon or "", [])
        q = "2️⃣ Which brands? (Separate with commas, e.g. Nike, Adidas, Salomon or all)"
        if sugg:
            q += "\nPopular brands:\n" + "\n".join(f"• {b}" for b in sugg)
        return q

    def answer(self, text: str) -> tuple[str, bool]:
        text = (text or "").strip()
        step = STEPS[self.step]
        if step == "keyword":
            if not text or is_all(text):
                return "Please write a product (e.g. kurtka).", False
            self.data["keyword"] = text
            self.step += 1
            return self._brand_question(), False
        if step == "brands":
            self.data["brands"] = [] if is_all(text) else split_list(text)
            self.step += 1
            return "3️⃣ Gender/category? (e.g. meskie, damskie, unisex or all)", False
        if step == "genders":
            g = parse_genders(text)
            if not g and not is_all(text):
                return "I didn't understand. Write meskie / damskie / unisex / dzieciece or all.", False
            self.data["genders"] = g
            self.step += 1
            return "4️⃣ Size? (e.g. M, L or 43, 44 or all)", False
        if step == "sizes":
            self.data["sizes"] = parse_sizes(text)
            self.step += 1
            return "5️⃣ Colour? (e.g. czarny, czerwony or all)", False
        if step == "colors":
            c = parse_colors(text)
            if not c and not is_all(text):
                return "I didn't recognise the colour. E.g. czarny, biały, niebieski, zielony… or all.", False
            self.data["colors"] = c
            self.step += 1
            return "6️⃣ Price range? (e.g. max 200, 100-300 or all)", False
        if step == "price":
            lo, hi = parse_price_range(text)
            if lo is None and hi is None and not is_all(text):
                return "I didn't understand the price. E.g. 200 (at most), 100-300 or all.", False
            self.data["price_min"], self.data["price_max"] = lo, hi
            self.subscription = Subscription(
                keyword=self.data["keyword"], brands=self.data["brands"], genders=self.data["genders"],
                sizes=self.data["sizes"], colors=self.data["colors"], price_min=lo, price_max=hi)
            self.step += 1
            return self.summary() + "\n\n✅ Confirm? (yes / no)", False
        if step == "confirm":
            if text.lower() in ("evet", "e", "yes", "y", "tak", "ok", "tamam"):
                return f"🤖 Bot created: {self.subscription.title()}\nIt will be scanned a few times a day; new products will be posted here.", True
            self.subscription = None
            return "Cancelled. Write /yeni to start over.", True
        return "", True

    def summary(self) -> str:
        s = self.subscription
        def show(v):
            return ", ".join(v) if v else "all"
        price = "all"
        if s.price_min is not None and s.price_max is not None:
            price = f"{s.price_min:g}–{s.price_max:g} zł"
        elif s.price_max is not None:
            price = f"at most {s.price_max:g} zł"
        elif s.price_min is not None:
            price = f"at least {s.price_min:g} zł"
        return (f"📋 Summary\nProduct: {s.keyword}\nBrands: {show(s.brands)}\nGender: {show(s.genders)}\n"
                f"Size: {show(s.sizes)}\nColour: {show(s.colors)}\nPrice: {price}")
