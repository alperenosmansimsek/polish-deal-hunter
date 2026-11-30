"""Normalization of user input and product attributes (PL / EN / TR aware)."""
from __future__ import annotations

import re

from .text import contains_word, contains_word_prefix, fold, is_all, split_list

# ---------------------------------------------------------------- keywords ----
# canonical product type -> (search query, prefixes that mark a relevant title, site categories)
PRODUCT_TYPES: dict[str, dict] = {
    "kurtka": {"query": "kurtka", "match": ["kurtk", "kurteczk", "jacket", "parka", "parki", "anorak", "wiatrowk", "softshell", "puchow", "katana", "ramoneska", "bomberka", "kurta"],
               "cats": ["sport", "fashion"]},
    "kamizelka": {"query": "kamizelka", "match": ["kamizelk", "bezrekawnik", "vest", "gilet"], "cats": ["sport", "fashion"]},
    "plaszcz": {"query": "płaszcz", "match": ["plaszcz", "coat", "trencz", "parka", "palto"], "cats": ["fashion", "sport"]},
    "buty": {"query": "buty", "match": ["buty", "butow", "obuwie", "sneaker", "trampk", "polbut", "kozak", "botk", "trzewik", "sandal", "klapk", "kapci", "mokasyn", "szpilk", "baleriny", "glany", "sztyblet", "shoe", "kicks", "running", "biegow", "trekkingow", "halowk", "korki", "lanki", "kalosz", "sniegowc", "espadryl", "loafers", "derby", "oxford"],
             "cats": ["sport", "fashion"]},
    "plecak": {"query": "plecak", "match": ["plecak", "backpack", "rucksack", "worek"], "cats": ["sport", "fashion"]},
    "bluza": {"query": "bluza", "match": ["bluz", "hoodie", "sweatshirt", "polar", "fleece", "kangur"], "cats": ["sport", "fashion"]},
    "spodnie": {"query": "spodnie", "match": ["spodni", "spodnie", "jeans", "dzins", "chinos", "joggery", "dresy", "legginsy", "pants", "trousers", "bojowki"], "cats": ["sport", "fashion"]},
    "koszulka": {"query": "koszulka", "match": ["koszulk", "t-shirt", "tshirt", "tee", "top", "polo", "longsleeve"], "cats": ["sport", "fashion"]},
    "koszula": {"query": "koszula", "match": ["koszul", "shirt"], "cats": ["fashion"]},
    "sweter": {"query": "sweter", "match": ["swetr", "sweter", "kardigan", "golf", "sweater"], "cats": ["fashion"]},
    "czapka": {"query": "czapka", "match": ["czapk", "beanie", "kominiark", "kapelusz", "bucket", "cap"], "cats": ["sport", "fashion"]},
    "rekawiczki": {"query": "rękawiczki", "match": ["rekawic", "gloves"], "cats": ["sport", "fashion"]},
    "laptop": {"query": "laptop", "match": ["laptop", "notebook", "ultrabook", "macbook", "chromebook"], "cats": ["electronics"]},
    "telefon": {"query": "smartfon", "match": ["smartfon", "telefon", "iphone", "galaxy", "phone", "redmi", "pixel"], "cats": ["electronics"]},
    "telewizor": {"query": "telewizor", "match": ["telewizor", "tv", "oled", "qled"], "cats": ["electronics"]},
    "sluchawki": {"query": "słuchawki", "match": ["sluchawk", "headphone", "earbuds", "airpods", "headset"], "cats": ["electronics"]},
    "monitor": {"query": "monitor", "match": ["monitor"], "cats": ["electronics"]},
    "konsola": {"query": "konsola", "match": ["konsol", "playstation", "ps5", "xbox", "nintendo", "switch"], "cats": ["electronics", "books_hobby"]},
    "perfumy": {"query": "perfumy", "match": ["perfum", "woda toaletowa", "woda perfumowana", "eau de", "edp", "edt"], "cats": ["beauty"]},
    "namiot": {"query": "namiot", "match": ["namiot", "tent"], "cats": ["sport"]},
    "spiwor": {"query": "śpiwór", "match": ["spiwor", "sleeping bag"], "cats": ["sport"]},
    "zegarek": {"query": "zegarek", "match": ["zegar", "watch", "smartwatch"], "cats": ["fashion", "electronics"]},
    "torba": {"query": "torba", "match": ["torb", "torebk", "bag", "nerka", "saszetk", "listonoszk"], "cats": ["fashion", "sport"]},
}

# user aliases (TR / EN / PL inflections) -> canonical product type
PRODUCT_ALIASES = {
    "kurtka": "kurtka", "kurtki": "kurtka", "kurtke": "kurtka", "mont": "kurtka", "ceket": "kurtka", "jacket": "kurtka",
    "parka": "kurtka", "kamizelka": "kamizelka", "yelek": "kamizelka", "vest": "kamizelka", "plaszcz": "plaszcz", "kaban": "plaszcz", "coat": "plaszcz",
    "buty": "buty", "but": "buty", "ayakkabi": "buty", "shoes": "buty", "sneakers": "buty", "obuwie": "buty", "bot": "buty",
    "plecak": "plecak", "canta sirt": "plecak", "sirt cantasi": "plecak", "backpack": "plecak",
    "bluza": "bluza", "sweatshirt": "bluza", "hoodie": "bluza", "spodnie": "spodnie", "pantolon": "spodnie", "pants": "spodnie",
    "koszulka": "koszulka", "tisort": "koszulka", "t-shirt": "koszulka", "tshirt": "koszulka", "koszula": "koszula", "gomlek": "koszula",
    "sweter": "sweter", "kazak": "sweter", "czapka": "czapka", "bere": "czapka", "sapka": "czapka", "rekawiczki": "rekawiczki", "eldiven": "rekawiczki",
    "laptop": "laptop", "notebook": "laptop", "telefon": "telefon", "smartfon": "telefon", "phone": "telefon",
    "telewizor": "telewizor", "tv": "telewizor", "televizyon": "telewizor", "sluchawki": "sluchawki", "kulaklik": "sluchawki", "headphones": "sluchawki",
    "monitor": "monitor", "konsola": "konsola", "perfumy": "perfumy", "parfum": "perfumy", "perfume": "perfumy",
    "namiot": "namiot", "cadir": "namiot", "spiwor": "spiwor", "uyku tulumu": "spiwor", "zegarek": "zegarek", "saat": "zegarek",
    "torba": "torba", "canta": "torba", "bag": "torba",
}

ALL_CATEGORIES = ["marketplace", "sport", "fashion", "electronics", "home", "beauty", "books_hobby", "kids", "grocery"]


def resolve_keyword(keyword: str) -> dict:
    """Return {'query', 'match', 'cats', 'canonical'} for a free-text keyword."""
    k = fold(keyword)
    canon = PRODUCT_ALIASES.get(k)
    if canon is None:
        for alias, c in PRODUCT_ALIASES.items():
            if k.startswith(alias) and len(alias) >= 4:
                canon = c
                break
    if canon:
        spec = PRODUCT_TYPES[canon]
        # keep the user's own words searchable too (e.g. "kurtka puchowa")
        query = keyword.strip() if len(k.split()) > 1 else spec["query"]
        match = list(spec["match"])
        extra = [w for w in k.split() if len(w) > 3 and w not in match]
        return {"canonical": canon, "query": query, "match": match, "cats": spec["cats"], "required": extra[1:] if len(k.split()) > 1 else []}
    words = k.split()
    stems = []
    for w in words:
        stems.append(w[:-2] if len(w) >= 6 else (w[:-1] if len(w) >= 5 else w))
    return {"canonical": None, "query": keyword.strip(), "match": [stems[0]] if stems else [k], "cats": [], "required": stems[1:]}


def keyword_matches(spec: dict, haystack_folded: str) -> bool:
    if not any(contains_word_prefix(haystack_folded, m) for m in spec["match"]):
        return False
    return all(contains_word_prefix(haystack_folded, r) for r in spec.get("required", []))


# ------------------------------------------------------------------ brands ----
BRAND_ALIASES = {
    "the north face": ["the north face", "north face", "tnf"],
    "helly hansen": ["helly hansen", "hh "],
    "columbia": ["columbia"],
    "jack wolfskin": ["jack wolfskin", "jack-wolfskin"],
    "salomon": ["salomon"],
    "new balance": ["new balance"],
    "under armour": ["under armour", "under armor"],
    "tommy hilfiger": ["tommy hilfiger", "tommy jeans"],
    "calvin klein": ["calvin klein"],
    "ralph lauren": ["ralph lauren", "polo ralph lauren"],
    "levi's": ["levi's", "levis", "levi strauss"],
    "4f": ["4f", "4 f"],
    "mammut": ["mammut"],
    "patagonia": ["patagonia"],
    "arc'teryx": ["arc'teryx", "arcteryx", "arc teryx"],
    "canada goose": ["canada goose"],
    "dr. martens": ["dr. martens", "dr martens", "doc martens"],
    "hugo boss": ["hugo boss", "boss"],
    "massimo dutti": ["massimo dutti"],
    "save the duck": ["save the duck"],
    "pme legend": ["pme legend"],
    "regatta": ["regatta"],
}


def canonical_brand(name: str) -> str:
    f = fold(name).replace("-", " ")
    for canon, aliases in BRAND_ALIASES.items():
        if f == canon or f in [fold(a).strip() for a in aliases]:
            return canon
    return f


def brand_patterns(brand: str) -> list[str]:
    canon = canonical_brand(brand)
    pats = {canon}
    for a in BRAND_ALIASES.get(canon, []):
        pats.add(fold(a).strip())
    pats.add(canon.replace(" ", "-"))
    pats.add(canon.replace(" ", ""))
    return [p for p in pats if p]


def brand_matches(brands: list[str], product_brand: str | None, haystack_folded: str) -> bool:
    if not brands:
        return True
    pb = fold(product_brand or "").replace("-", " ")
    for b in brands:
        for pat in brand_patterns(b):
            pat_sp = pat.replace("-", " ")
            if pb and (pb == pat_sp or contains_word(pb, pat_sp)):
                return True
            if len(pat) >= 3 and contains_word(haystack_folded, pat):
                return True
    return False


# ------------------------------------------------------------------ gender ----
GENDER_INPUT = {
    "male": ["meskie", "meski", "meska", "mesk", "men", "mens", "man", "erkek", "bay", "m", "male", "chlopiec"],
    "female": ["damskie", "damski", "damska", "damsk", "women", "womens", "woman", "kadin", "bayan", "k", "w", "female", "kobieta", "kobiece"],
    "unisex": ["unisex", "uni"],
    "kids": ["dzieciece", "dzieci", "dziecko", "kids", "kid", "cocuk", "child", "junior", "jr"],
}
_G_PATTERNS = {
    "male": [r"mesk", r"mezczyz", r"\bmen\b", r"\bmens\b", r"\bmen's", r"\bfor men\b", r"\bherren\b", r"\bmale\b", r"\bdla niego\b", r"/men/", r"/on/", r"-men-", r"/mezczyzni"],
    "female": [r"damsk", r"kobiet", r"\bwomen", r"women's", r"\bwoman\b", r"\blady\b", r"\bladies\b", r"\bdamen\b", r"\bdla niej\b", r"\bfemale\b", r"/women/", r"/ona/", r"-women-", r"\bwmns\b"],
    "kids": [r"dzieci", r"dzieck", r"\bjunior", r"\bkids?\b", r"chlopi", r"dziewcz", r"\byouth\b", r"\bjr\b", r"niemowl", r"\bbaby\b", r"/dziecko/", r"\bgs\b"],
    "unisex": [r"unisex"],
}


def parse_genders(answer: str) -> list[str]:
    if is_all(answer):
        return []
    out = []
    for item in split_list(answer.replace(" ve ", ",").replace(" i ", ",").replace(" and ", ",")):
        f = fold(item)
        for g, words in GENDER_INPUT.items():
            if f in words or any(f.startswith(w) for w in words if len(w) > 3):
                if g not in out:
                    out.append(g)
    return out


def detect_gender(haystack_folded: str) -> set[str]:
    found = set()
    for g, pats in _G_PATTERNS.items():
        if any(re.search(p, haystack_folded) for p in pats):
            found.add(g)
    return found


def gender_matches(wanted: list[str], haystack_folded: str) -> bool:
    if not wanted:
        return True
    found = detect_gender(haystack_folded)
    if not found:
        return True          # unknown -> keep (most listings do not say)
    if "kids" in found and "kids" not in wanted:   # 'Youth Unisex ...' is still a kids' item
        return False
    if "unisex" in found and ("male" in wanted or "female" in wanted or "unisex" in wanted):
        return True
    if "male" in found and "female" in found:   # e.g. "męskie i damskie" -> effectively unisex
        return bool({"male", "female", "unisex"} & set(wanted))
    if "kids" in found and "kids" not in wanted:
        return False
    return bool(found & set(wanted)) or (found == {"kids"} and "kids" in wanted)


# ------------------------------------------------------------------- color ----
COLORS = {
    "black": ["czarn", "black", "siyah", "schwarz", "noir", "nero", "negro", "onyx", "anthracite", "antracyt"],
    "white": ["bial", "white", "beyaz", "ecru", "kremow", "cream", "off white", "offwhite", "ivory"],
    "grey": ["szar", "grey", "gray", "gri", "grafit", "srebr", "silver", "popiel", "melanz"],
    "blue": ["niebiesk", "blue", "mavi", "granat", "navy", "lacivert", "blekit", "turkus", "jeans", "denim", "kobalt", "indigo"],
    "red": ["czerwon", "red", "kirmizi", "bordo", "burgund", "wisni", "karmin", "maroon"],
    "green": ["zielon", "green", "yesil", "khaki", "oliw", "olive", "militar", "butelk", "mieto", "mint"],
    "beige": ["bez", "bezow", "beige", "camel", "piaskow", "sand", "taupe", "nude", "karmel"],
    "brown": ["braz", "brown", "kahve", "kahverengi", "czekolad", "cognac", "koniak", "orzech", "mokka"],
    "pink": ["roz", "rozow", "pink", "pembe", "fuksj", "magent", "pudrow"],
    "purple": ["fiolet", "purple", "mor", "lila", "liliow", "lawend", "sliw", "violet"],
    "yellow": ["zolt", "yellow", "sari", "musztard", "cytryn", "mustard"],
    "orange": ["pomarancz", "orange", "turuncu", "koral", "coral", "brzoskw", "rudy"],
    "multi": ["wielokolor", "multi", "kolorow", "print", "wzor", "moro", "camo", "kratk"],
    "gold": ["zlot", "gold", "altin"],
}
# short ambiguous stems need word-start + they must not be other words
_SHORT_STOP = {"bez": ["bez kaptura", "bez rekaw", "bezrekaw", "bez szwu", "bez metki", "bezpiecz", "bezprzewod"],
               "roz": ["rozmiar", "rozpin", "rozm", "rozk", "rozci", "rozow"], "mor": ["morel", "morsk", "mors"],
               "red": ["redukc"], "sari": [], "gri": ["grip"], "rudy": []}


def parse_colors(answer: str) -> list[str]:
    if is_all(answer):
        return []
    out = []
    for item in split_list(answer):
        f = fold(item)
        for canon, stems in COLORS.items():
            if f == canon or any(f.startswith(s) for s in stems):
                if canon not in out:
                    out.append(canon)
                break
    return out


def detect_colors(haystack_folded: str) -> set[str]:
    found = set()
    for canon, stems in COLORS.items():
        for s in stems:
            if not contains_word_prefix(haystack_folded, s):
                continue
            if s in _SHORT_STOP:
                stripped = haystack_folded
                for stop in _SHORT_STOP[s]:
                    stripped = stripped.replace(stop, " ")
                if not contains_word_prefix(stripped, s):
                    continue
            if len(s) <= 3 and not contains_word(haystack_folded, s) and s not in ("bez", "roz", "mor"):
                continue
            found.add(canon)
            break
    return found


def color_matches(wanted: list[str], haystack_folded: str, color_field: str | None = None) -> bool:
    if not wanted:
        return True
    src = fold(color_field) if color_field else haystack_folded
    found = detect_colors(src)
    if not found and color_field:
        found = detect_colors(haystack_folded)
    if not found:
        return True   # unknown color -> keep
    return bool(found & set(wanted))


# -------------------------------------------------------------------- sizes ----
_LETTER_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL"]
_LETTER_ALIASES = {"XXL": "2XL", "XXXL": "3XL", "XXXXL": "4XL", "2XS": "XXS"}


def canonical_size(s: str) -> str:
    t = s.strip().upper().replace(" ", "")
    t = t.replace("½", ".5").replace("⅓", ".33").replace("⅔", ".67").replace("1/3", ".33").replace("2/3", ".67").replace(",", ".")
    t = re.sub(r"^(EU|EUR|ROZMIAR|SIZE|ROZM\.?)[:]?", "", t)
    t = _LETTER_ALIASES.get(t, t)
    m = re.fullmatch(r"(\d{2})\.(\d+)", t)
    if m:
        return f"{m.group(1)}.{m.group(2)[:2]}"
    return t


def parse_sizes(answer: str) -> list[str]:
    if is_all(answer):
        return []
    out = []
    for item in re.split(r"[,;\s]+(?![½⅓⅔]|\d/\d)", answer.strip()):
        item = item.strip()
        if item:
            c = canonical_size(item)
            if c and c not in out:
                out.append(c)
    return out


def _size_matches_one(wanted: str, have: str) -> bool:
    if wanted == have:
        return True
    if re.fullmatch(r"\d{2}(\.\d+)?", wanted) and re.fullmatch(r"\d{2}(\.\d+)?", have):
        # 43 matches 43, 43.33, 43.5 ; 43.5 matches only 43.5
        if "." in wanted:
            return abs(float(wanted) - float(have)) < 0.2
        return have.split(".")[0] == wanted
    if "/" in have:   # "S/M", "M/L", "40/42"
        return wanted in have.split("/")
    return False


def sizes_match(wanted: list[str], available: list[str] | None) -> bool | None:
    """True/False if we know the available sizes, None if unknown."""
    if not wanted:
        return True
    if available is None:
        return None
    have = [canonical_size(a) for a in available]
    return any(_size_matches_one(w, h) for w in wanted for h in have)


def sizes_in_text(wanted: list[str], text_folded: str) -> bool:
    """Marketplace titles often say 'rozmiar M' / 'r. 43' — accept that as evidence."""
    for w in wanted:
        wl = w.lower()
        if re.search(rf"(?:rozmiar|rozm\.?|r\.|size|roz\.)\s*:?\s*{re.escape(wl)}(?![a-z0-9])", text_folded):
            return True
    return False


_SZ = r"(?:[2-5]\s?xl|x{1,3}l|x{0,2}s|m|l|[0-9]{2}(?:[.,][0-9])?(?:\s?[12]/3)?)"


def detect_sizes_in_text(text_folded: str) -> list[str] | None:
    """Sizes written in (mostly marketplace) titles: 'rozmiar M', 'r. XL', 'Roz S', 'r.XXL',
    '... czarny XXL', 'XXL Męska kurtka', '... - S'."""
    t = text_folded.strip()
    m = re.search(rf"\b(?:rozmiar|rozm\.?|roz\.?|r\.|size|sz\.)\s*:?\s*({_SZ}(?:\s*/\s*{_SZ})*)(?![a-z0-9])", t)
    if not m:
        m = (re.search(r"(?:^|\s)((?:[2-5]\s?xl|x{1,3}l|x{1,2}s))$", t)          # trailing multi-letter size
             or re.search(r"^((?:[2-5]\s?xl|x{1,3}l|x{1,2}s))\s", t)             # leading multi-letter size
             or re.search(r"\s[-–,/]\s*(s|m|l|xl)$", t))                         # '... - S'
    if not m:
        return None
    raw = re.split(r"\s*/\s*(?=[a-z])", m.group(1))
    return [canonical_size(x.replace(" ", "")) for x in raw]


# -------------------------------------------------------------------- price ----
def parse_price_range(answer: str) -> tuple[float | None, float | None]:
    if is_all(answer):
        return None, None
    f = fold(answer).replace("zl", "").replace("pln", "")
    nums = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", f)]
    if not nums:
        return None, None
    if len(nums) >= 2:
        return min(nums[:2]), max(nums[:2])
    if re.search(r"\b(min|od|en az|from|above|ustu|uzeri)\b|\+$|>", f):
        return nums[0], None
    return None, nums[0]
