"""The product catalog, and the stylist's understanding of what a customer wants.

``parse_wish`` reads a request like "mehndi ke liye kuch peela, 6k tak, size M" and pulls
out the occasion, colour, type of piece, fabric, who it is for, a budget and a size, in
English, Roman Urdu or Urdu. ``search`` ranks the catalog against that wish. The model
(Claude, or the offline demo model) calls these through the search_products tool; the
ranking rules live here in code, so a reply can only show products that really exist,
at their real prices, in sizes that are really in stock.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

FREE_DELIVERY_FROM = 3000  # from the shipping policy
DELIVERY_CHARGE = 250
COD_LIMIT = 25000
SIZES = ("XS", "S", "M", "L", "XL")


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    category: str
    for_: str  # women, men or unisex
    price: int
    fabric: str
    colours: tuple[str, ...]
    occasions: tuple[str, ...]
    sizes: dict[str, int]
    swatch: str
    note: str
    was: int | None = None
    final_sale: bool = False
    bestseller: bool = False
    rating: float = 0.0
    reviews: int = 0

    @property
    def one_size(self) -> bool:
        return len(self.sizes) == 1 and next(iter(self.sizes)) not in SIZES

    def in_stock(self, size: str) -> bool:
        return self.sizes.get(size, 0) > 0

    def card(self) -> dict[str, Any]:
        """What the chat shows: everything a product card needs, nothing more."""
        return {
            "id": self.id,
            "name": self.name,
            "price": self.price,
            "was": self.was,
            "fabric": self.fabric,
            "for": self.for_,
            "swatch": self.swatch,
            "note": self.note,
            "rating": self.rating,
            "reviews": self.reviews,
            "bestseller": self.bestseller,
            "final_sale": self.final_sale,
            "occasions": list(self.occasions),
            "sizes": [{"size": s, "in_stock": n > 0} for s, n in self.sizes.items()],
        }


@cache
def load_catalog() -> tuple[Product, ...]:
    raw = json.loads(
        resources.files("support_bot").joinpath("data/products.json").read_text("utf-8")
    )
    return tuple(
        Product(
            id=p["id"],
            name=p["name"],
            category=p["category"],
            for_=p["for"],
            price=p["price"],
            fabric=p["fabric"],
            colours=tuple(p["colours"]),
            occasions=tuple(p["occasions"]),
            sizes=dict(p["sizes"]),
            swatch=p["swatch"],
            note=p["note"],
            was=p.get("was"),
            final_sale=p.get("final_sale", False),
            bestseller=p.get("bestseller", False),
            rating=p.get("rating", 0.0),
            reviews=p.get("reviews", 0),
        )
        for p in raw
    )


def by_id(product_id: str) -> Product | None:
    pid = product_id.strip().upper()
    return next((p for p in load_catalog() if p.id == pid), None)


# --- understanding a wish -------------------------------------------------------------

OCCASIONS: dict[str, tuple[str, ...]] = {
    "wedding": ("wedding", "weddings", "shaadi", "shadi", "shaadi", "barat", "baraat",
                "walima", "valima", "shaadiyon", "شادی", "بارات", "ولیمہ"),
    "mehndi": ("mehndi", "mehendi", "mehandi", "mayun", "mayon", "dholki", "مہندی", "مایوں",
               "ڈھولکی"),
    "nikkah": ("nikkah", "nikah", "نکاح"),
    "eid": ("eid", "عید", "chand raat"),
    "party": ("party", "dinner", "function", "dawat", "daawat", "evening", "پارٹی", "دعوت"),
    # "work" alone is not enough: "how do exchanges work?" is not about office wear.
    "office": ("office", "for work", "to work", "workwear", "work wear", "job", "daftar",
               "university", "uni", "college", "class", "دفتر"),
    "casual": ("casual", "everyday", "daily", "rozana", "routine", "ghar", "روزانہ"),
    "winter": ("winter", "cold", "sardi", "sardiyon", "sardiyan", "murree", "warm", "thand",
               "سردی", "سردیوں", "ٹھنڈ"),
    "summer": ("summer", "hot", "garmi", "garmiyon", "گرمی", "گرمیوں"),
    "gift": ("gift", "present", "tohfa", "تحفہ", "gifting"),
    "jummah": ("jummah", "juma", "jumma", "jumah", "جمعہ"),
    "cultural": ("sindhi", "cultural", "traditional", "culture", "ثقافتی"),
}  # fmt: skip
COLOURS: dict[str, tuple[str, ...]] = {
    "red": ("red", "laal", "lal", "maroon", "سرخ", "لال"),
    "pink": ("pink", "rose", "gulabi", "coral", "peach", "گلابی"),
    "yellow": ("yellow", "mustard", "haldi", "peela", "peeli", "zard", "پیلا", "پیلی", "زرد"),
    "green": ("green", "mint", "emerald", "olive", "hara", "hari", "sabz", "ہرا", "ہری", "سبز"),
    "blue": ("blue", "navy", "indigo", "sky", "neela", "neeli", "نیلا", "نیلی"),
    "black": ("black", "kala", "kaala", "kaali", "kali", "کالا", "کالی", "سیاہ"),
    "white": ("white", "ivory", "cream", "safed", "sufaid", "سفید"),
    "grey": ("grey", "gray", "charcoal", "سرمئی"),
    "gold": ("gold", "golden", "sunehra", "sunehri", "سنہری"),
    "purple": ("purple", "lilac", "jamni", "جامنی"),
    "orange": ("orange", "narangi", "نارنجی"),
    "brown": ("brown", "beige", "camel", "bhoora", "بھورا"),
}  # fmt: skip
CATEGORIES: dict[str, tuple[str, ...]] = {
    "kurta": ("kurta", "kurtas", "kurti", "kurtay", "shirt", "shirts", "qameez", "kameez",
              "top", "tops", "کرتا", "کرتے", "قمیض"),
    "dupatta": ("dupatta", "dupattas", "dopatta", "chunri", "دوپٹہ", "دوپٹے"),
    "shawl": ("shawl", "shawls", "chadar", "chaddar", "stole", "wrap", "شال", "چادر"),
    "trousers": ("trousers", "trouser", "pants", "shalwar", "salwar", "pajama", "شلوار",
                 "پاجامہ"),
    "waistcoat": ("waistcoat", "waistcoats", "vest", "sadri", "واسکٹ", "صدری"),
    "set": ("gharara", "sharara", "lehnga", "lehenga", "set", "غرارہ"),
    "unstitched": ("unstitched", "unsewn", "an sila", "ان سلا"),
}  # fmt: skip
WHO: dict[str, tuple[str, ...]] = {
    "men": ("men", "man", "mens", "male", "gents", "husband", "father", "dad", "abbu",
            "abba", "papa", "brother", "bhai", "son", "beta", "mard", "groom", "dulha",
            "شوہر", "ابو", "بھائی", "مرد", "بیٹا", "دولہا"),
    "women": ("women", "woman", "womens", "ladies", "lady", "female", "wife", "mother",
              "mom", "mum", "ammi", "amma", "sister", "behen", "bahan", "daughter", "beti",
              "girl", "aurat", "bride", "dulhan", "بیوی", "امی", "بہن", "بیٹی", "خاتون",
              "دلہن"),
}  # fmt: skip
FABRICS = ("khaddar", "lawn", "chiffon", "wool", "silk", "cotton", "linen", "velvet",
           "organza")  # fmt: skip
URDU_FABRICS = {"کھدر": "khaddar", "لان": "lawn", "شیفون": "chiffon", "اون": "wool",
                 "ریشم": "silk", "ریشمی": "silk", "کاٹن": "cotton", "مخمل": "velvet"}  # fmt: skip

_BUDGET_UNDER = re.compile(
    r"(?:under|below|less than|within|upto|up to|max|maximum|budget(?: is| of)?|no more than"
    r"|andar|کے اندر|سے کم)\s*(?:of\s*)?(?:rs\.?|pkr|rupees?)?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\b",
    re.I,
)
_BUDGET_TAK = re.compile(
    r"(?:rs\.?|pkr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:rs|rupees?|روپے)?\s*"
    r"(?:tak|takk|se kam|tk|or less|max|تک|سے کم)\b",
    re.I,
)
_BUDGET_OVER = re.compile(
    r"(?:above|over|more than|at least|se zyada|se ziada|سے زیادہ)\s*(?:rs\.?|pkr)?\s*"
    r"(\d[\d,]*(?:\.\d+)?)\s*(k)?\b",
    re.I,
)
_AROUND = re.compile(
    r"(?:around|about|approx|lagbhag|taqreeban|تقریباً)\s*(?:rs\.?|pkr)?\s*(\d[\d,]*)\s*(k)?\b",
    re.I,
)
_SIZE_NAMED = re.compile(r"\bsize\s*(xs|s|m|l|xl|xxl)\b|\b(xs|s|m|l|xl|xxl)\s*size\b", re.I)
_SIZE_BARE = re.compile(r"(?<![\w'’])(XS|S|M|L|XL|XXL)(?![\w'’])")
_SIZE_WORDS = {"extra small": "XS", "small": "S", "medium": "M", "large": "L",
               "extra large": "XL", "chhota": "S", "bara": "L"}  # fmt: skip
_TOKEN = re.compile(r"[a-z0-9']+|[؀-ۿ]+")


# Amounts said out loud, as voice input writes them: "five thousand", "paanch hazar",
# "پانچ ہزار", "dhai hazar" (2,500), "5 thousand".
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
    "twenty": 20, "twenty five": 25, "thirty": 30, "fifty": 50,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "chay": 6, "che": 6, "saat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10,
    "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20, "pachees": 25, "tees": 30,
    "pachas": 50, "dedh": 1.5, "dhai": 2.5, "arhai": 2.5, "dhaai": 2.5,
    "ایک": 1, "دو": 2, "تین": 3, "چار": 4, "پانچ": 5, "چھ": 6, "چھے": 6, "سات": 7,
    "آٹھ": 8, "نو": 9, "دس": 10, "گیارہ": 11, "بارہ": 12, "پندرہ": 15, "بیس": 20,
    "پچیس": 25, "تیس": 30, "پچاس": 50, "ڈیڑھ": 1.5, "ڈھائی": 2.5,
}  # fmt: skip
_NUM = "|".join(sorted((re.escape(w) for w in _NUMBER_WORDS), key=len, reverse=True))
_SPOKEN = re.compile(
    rf"(?<!\w)(?:(saadhe|sarhe|ساڑھے)\s+)?({_NUM}|\d+(?:\.\d+)?)\s*"
    rf"(?:thousand|hazar|hazaar|hazaar|ہزار)(?!\w)"
    rf"(?:\s+(?:and\s+)?({_NUM}|\d+)\s*(?:hundred|sau|سو)(?!\w))?",
    re.IGNORECASE,
)


def _spoken_numbers(text: str) -> str:
    def digits(m: re.Match[str]) -> str:
        def value(word: str) -> float:
            return _NUMBER_WORDS.get(word.lower(), 0) or float(word)

        amount = value(m.group(2)) * 1000 + (500 if m.group(1) else 0)
        if m.group(3):
            amount += value(m.group(3)) * 100
        return str(int(amount))

    return _SPOKEN.sub(digits, text)


def _amount(number: str, k: str | None) -> int:
    value = float(number.replace(",", ""))
    return int(value * 1000) if k else int(value)


def _has(text: str, words: tuple[str, ...] | list[str]) -> bool:
    return any(re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", text) for w in words)


@dataclass
class Wish:
    """What a customer asked for. Every field is optional."""

    occasions: set[str] = field(default_factory=set)
    colours: set[str] = field(default_factory=set)
    colour_words: set[str] = field(default_factory=set)
    categories: set[str] = field(default_factory=set)
    fabrics: set[str] = field(default_factory=set)
    who: str | None = None
    max_price: int | None = None
    min_price: int | None = None
    size: str | None = None
    sale: bool = False
    popular: bool = False
    cheapest: bool = False
    names: set[str] = field(default_factory=set)

    def is_empty(self) -> bool:
        return not (
            self.occasions or self.colours or self.categories or self.fabrics or self.who
            or self.max_price or self.min_price or self.size or self.sale or self.popular
            or self.cheapest or self.names
        )  # fmt: skip

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in ("occasions", "colours", "categories", "fabrics"):
            if getattr(self, key):
                out[key] = sorted(getattr(self, key))
        for key in ("who", "max_price", "min_price", "size"):
            if getattr(self, key):
                out[key] = getattr(self, key)
        if self.names:
            out["products"] = sorted(self.names)
        for key in ("sale", "popular", "cheapest"):
            if getattr(self, key):
                out[key] = True
        return out


def parse_wish(text: str) -> Wish:
    text = _spoken_numbers(text)
    low = text.lower()
    wish = Wish()
    for name, words in OCCASIONS.items():
        if _has(low, words):
            wish.occasions.add(name)
    for name, words in COLOURS.items():
        for w in words:
            if _has(low, (w,)):
                wish.colours.add(name)
                wish.colour_words.add(w)
    for name, words in CATEGORIES.items():
        if _has(low, words):
            wish.categories.add(name)
    wish.fabrics = {f for f in FABRICS if _has(low, (f,))}
    wish.fabrics |= {f for u, f in URDU_FABRICS.items() if u in text}
    for who, words in WHO.items():
        if _has(low, words):
            wish.who = who if wish.who is None else None  # both named: no filter
    if m := _BUDGET_UNDER.search(text) or _BUDGET_TAK.search(text):
        wish.max_price = _amount(m.group(1), m.group(2))
    elif m := _AROUND.search(text):
        wish.max_price = int(_amount(m.group(1), m.group(2)) * 1.15)
    if m := _BUDGET_OVER.search(text):
        wish.min_price = _amount(m.group(1), m.group(2))
    if m := _SIZE_NAMED.search(text):
        wish.size = (m.group(1) or m.group(2)).upper()
    elif m := _SIZE_BARE.search(text):
        wish.size = m.group(1)
    else:
        for phrase, size in sorted(_SIZE_WORDS.items(), key=lambda x: -len(x[0])):
            if _has(low, (phrase,)) and _has(low, ("size", "fit", "medium", "large", "small")):
                wish.size = size
                break
    wish.sale = _has(low, ("sale", "discount", "discounted", "offer", "offers", "سیل"))
    wish.popular = _has(
        low,
        ("best seller", "best sellers", "bestseller", "bestsellers", "best selling",
         "best-selling", "popular", "top rated", "most liked", "reviews", "ratings",
         "rating", "trending", "mashhoor", "zyada bikne", "ziada bikne", "bikne wala",
         "bikne wali", "sab se zyada bikta", "مشہور", "زیادہ بکنے"),
    )  # fmt: skip
    wish.cheapest = _has(
        low, ("cheap", "cheapest", "sasta", "sasti", "saste", "affordable", "kam qeemat",
              "lowest price", "سستا", "سستی")
    )  # fmt: skip
    wish.names = {p.id for p in load_catalog() if _distinctive_hit(low, p)}
    return wish


_GENERIC = {"kurta", "shawl", "dupatta", "men's", "mens", "set", "suit", "white", "cotton",
            "wool", "lawn", "kurtas", "trousers"}  # fmt: skip


# Occasion, colour, type and fabric words describe a wish, not one product, even when
# only one product's name uses them ("mehndi", "haldi").
_VOCAB = {
    w for table in (OCCASIONS, COLOURS, CATEGORIES) for words in table.values() for w in words
} | set(FABRICS)


def _name_words(p: Product) -> set[str]:
    return {w for w in _TOKEN.findall(p.name.lower()) if len(w) > 2 and w not in ("and",)}


def _distinctive_hit(low: str, p: Product) -> bool:
    """The customer named this product: a word only its name has ("ajrak", "phulkari"),
    or two words of its name ("khaddar kurta", "indigo stripe")."""
    words = set(_TOKEN.findall(low))
    mine = _name_words(p)
    others = set().union(*(_name_words(q) for q in load_catalog() if q.id != p.id))
    unique = (mine - others - _GENERIC - _VOCAB) & words
    return bool(unique) or len(mine & words - {"kurta"}) >= 2


# --- searching -------------------------------------------------------------------------


def _colour_family(p: Product) -> set[str]:
    return {fam for fam, words in COLOURS.items() if set(p.colours) & set(words)}


def score(p: Product, wish: Wish) -> float:
    s = 0.0
    s += 3 * len(wish.occasions & set(p.occasions))
    s += 2 * len(wish.colours & _colour_family(p)) + len(wish.colour_words & set(p.colours))
    s += 2 * (p.fabric in wish.fabrics or any(f in p.fabric for f in wish.fabrics))
    s += 2 * (p.category in wish.categories)
    s += 4 * (p.id in wish.names)
    s += 1.5 * (wish.popular and p.bestseller)
    s += 0.05 * p.rating
    return s


def _passes(p: Product, wish: Wish, budget: bool = True) -> bool:
    if wish.who and p.for_ not in (wish.who, "unisex"):
        return False
    if wish.categories and p.category not in wish.categories and p.id not in wish.names:
        return False
    if budget and wish.max_price and p.price > wish.max_price:
        return False
    if budget and wish.min_price and p.price < wish.min_price:
        return False
    if wish.size and not p.one_size and not p.in_stock(wish.size):
        return False
    if wish.sale and not p.was:
        return False
    return not (wish.fabrics and not any(f in p.fabric for f in wish.fabrics))


def search(wish: Wish, limit: int = 4, exclude: tuple[str, ...] = ()) -> dict[str, Any]:
    """The best products for a wish, and a note when the budget had to be relaxed."""
    pool = [p for p in load_catalog() if p.id not in exclude]
    note = ""
    hits = [p for p in pool if _passes(p, wish)]
    if not hits and (wish.max_price or wish.min_price):
        hits = [p for p in pool if _passes(p, wish, budget=False)]
        if hits:
            note = "nothing_in_budget"
    if not hits and (wish.occasions or wish.colours):
        # Keep the budget, drop the harder filters (type, fabric, size, sale).
        loose = Wish(occasions=wish.occasions, colours=wish.colours, who=wish.who,
                     max_price=wish.max_price, min_price=wish.min_price)  # fmt: skip
        hits = [p for p in pool if _passes(p, loose)]
        note = "closest" if hits else note
    # Narrow step by step: the product they named, then the occasion, then the colour.
    # A step that would leave nothing is skipped and reported, so the reply can say so.
    missed = []
    steps: tuple[tuple[str, bool, Callable[[Product], bool]], ...] = (
        ("product", bool(wish.names), lambda p: p.id in wish.names),
        ("occasion", bool(wish.occasions), lambda p: bool(wish.occasions & set(p.occasions))),
        ("colour", bool(wish.colours), lambda p: bool(wish.colours & _colour_family(p))),
    )
    for label, asked, keep in steps:
        if not asked or not hits:
            continue
        kept = [p for p in hits if keep(p)]
        if kept:
            hits = kept
        else:
            missed.append(label)
    if wish.cheapest or note == "nothing_in_budget" and wish.max_price:
        hits.sort(key=lambda p: (p.price, -score(p, wish)))
    else:
        hits.sort(key=lambda p: (-score(p, wish), -p.reviews))
    return {
        "understood": wish.describe(),
        "results": [p.card() for p in hits[:limit]],
        "more": max(0, len(hits) - limit),
        "note": note,
        "missed": missed,
    }


# --- the bag ---------------------------------------------------------------------------


def bag_summary(rows: list[tuple[str, str, int]]) -> dict[str, Any]:
    """Lines, subtotal, delivery and total for (product id, size, quantity) rows."""
    lines = []
    subtotal = 0
    for pid, size, qty in rows:
        p = by_id(pid)
        if p is None:
            continue
        line = p.price * qty
        subtotal += line
        lines.append(
            {"id": p.id, "name": p.name, "size": size, "qty": qty, "price": p.price,
             "line": line, "swatch": p.swatch}
        )  # fmt: skip
    delivery = 0 if subtotal >= FREE_DELIVERY_FROM or not lines else DELIVERY_CHARGE
    total = subtotal + delivery
    return {
        "items": lines,
        "count": sum(item["qty"] for item in lines),
        "subtotal": subtotal,
        "delivery": delivery,
        "total": total,
        "free_delivery_gap": max(0, FREE_DELIVERY_FROM - subtotal) if lines else 0,
        "cash_on_delivery_ok": total <= COD_LIMIT,
    }
