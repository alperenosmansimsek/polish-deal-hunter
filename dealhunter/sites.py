from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote, quote_plus

import yaml

from . import config


@dataclass
class Site:
    domain: str                      # e.g. "hellyhansen.com/pl_pl"
    cats: list[str] = field(default_factory=list)
    search: str | None = None        # template from sites.yaml (wins over discovered); "a || b" = several
    brand: str | None = None
    mode: str | None = None
    enabled: bool = True

    @property
    def host(self) -> str:
        return self.domain.split("/")[0]

    @property
    def key(self) -> str:
        return self.domain

    @property
    def base_url(self) -> str:
        host, _, path = self.domain.partition("/")
        prefix = "" if host.count(".") >= 2 and not host.endswith((".com.pl", ".net.pl")) else "www."
        return f"https://{prefix}{host}/" + (path.strip("/") + "/" if path else "")


def load_sites(path=None) -> list[Site]:
    with open(path or config.SITES_FILE, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    out = []
    for row in data.get("sites", []):
        search = row.get("search")
        if isinstance(search, list):          # several listings (e.g. men's + women's) -> scanned one after another
            search = " || ".join(search)
        out.append(Site(domain=row["domain"], cats=row.get("cats") or [], search=search,
                        brand=row.get("brand"), mode=row.get("mode"), enabled=row.get("enabled", True)))
    return out


def fill_template(template: str, query: str) -> str:
    return (template.replace("{q}", quote_plus(query))
            .replace("{q_dash}", quote("-".join(query.lower().split())))
            .replace("{q_raw}", quote(query)))
