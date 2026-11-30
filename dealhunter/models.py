from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field


@dataclass
class Product:
    url: str
    title: str
    price: float | None = None
    old_price: float | None = None
    currency: str = "PLN"
    brand: str | None = None
    image: str | None = None
    context: str = ""            # surrounding card text, used for brand/gender/color detection
    site: str = ""
    source: str = ""             # jsonld | embedded | cards
    sizes: list[str] | None = None   # available sizes if known
    color: str | None = None
    gender_hint: str | None = None

    @property
    def discount_pct(self) -> int | None:
        if self.price and self.old_price and self.old_price > self.price:
            return round((1 - self.price / self.old_price) * 100)
        return None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["discount_pct"] = self.discount_pct
        d.pop("context", None)
        return d


@dataclass
class Subscription:
    keyword: str
    brands: list[str] = field(default_factory=list)      # empty = all
    genders: list[str] = field(default_factory=list)     # canonical: male/female/unisex/kids; empty = all
    sizes: list[str] = field(default_factory=list)       # canonical sizes; empty = all
    colors: list[str] = field(default_factory=list)      # canonical colors; empty = all
    price_min: float | None = None
    price_max: float | None = None
    categories: list[str] = field(default_factory=list)  # site groups; empty = auto from keyword
    name: str = ""
    id: int | None = None
    active: bool = True
    chat_ref: str | None = None   # free slot for the Telegram chat/topic id
    created_at: str | None = None

    def title(self) -> str:
        if self.name:
            return self.name
        parts = [self.keyword]
        if self.brands:
            parts.append("/".join(self.brands))
        if self.sizes:
            parts.append(",".join(self.sizes))
        if self.price_max:
            parts.append(f"≤{self.price_max:g} zł")
        return " · ".join(parts)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_row(cls, row) -> "Subscription":
        return cls(
            id=row["id"], keyword=row["keyword"], name=row["name"] or "",
            brands=json.loads(row["brands"]), genders=json.loads(row["genders"]),
            sizes=json.loads(row["sizes"]), colors=json.loads(row["colors"]),
            price_min=row["price_min"], price_max=row["price_max"],
            categories=json.loads(row["categories"]), active=bool(row["active"]),
            chat_ref=row["chat_ref"], created_at=row["created_at"],
        )


@dataclass
class Deal:
    subscription_id: int
    product: Product
    reason: str = "new"   # new | price_drop
    previous_price: float | None = None
    size_note: str | None = None
