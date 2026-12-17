"""The shop's policy pages, split into sections and searchable in three languages.

The model is asked to search in English, but customers' own words often reach the
search too, so a small glossary maps common Urdu and Roman Urdu words onto the
English terms the policy pages use.
"""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

_TOKEN = re.compile(r"[a-z0-9]+|[؀-ۿ]+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "should",
        "so",
        "than",
        "that",
        "the",
        "their",
        "then",
        "there",
        "these",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "would",
        "you",
        "my",
        "your",
        "me",
        "we",
        "our",
        # Every question is about a policy; the word itself only matches pages that
        # mention "the returns policy" in passing.
        "policy",
        "policies",
    ]
)

# Urdu and Roman Urdu words -> English words used in the policy pages.
GLOSSARY: dict[str, str] = {
    # returns and refunds
    "back": "return",
    "wapas": "return",
    "wapis": "return",
    "wapsi": "return",
    "واپس": "return",
    "واپسی": "return",
    "ریٹرن": "return",
    "refund": "refund refunds",
    "ریفنڈ": "refund",
    "paisay": "refund money",
    "paise": "refund money",
    "pese": "refund money",
    "پیسے": "refund money",
    "رقم": "refund money",
    # exchanges and sizes
    "badalna": "exchange",
    "badal": "exchange",
    "badli": "exchange",
    "tabdeel": "exchange",
    "بدلنا": "exchange",
    "بدل": "exchange",
    "تبدیل": "exchange change",
    "ایکسچینج": "exchange",
    "naap": "size measurements",
    "سائز": "size",
    "chota": "size",
    "bara": "size",
    "bada": "size",
    # delivery
    "ayega": "delivery days arrive",
    "aayega": "delivery days arrive",
    "aaega": "delivery arrive",
    "pohnchega": "delivery arrive",
    "pohanch": "delivery arrive",
    "kab": "when days",
    "ڈلیوری": "delivery",
    "پہنچے": "delivery arrive",
    "پہنچے گا": "delivery",
    "آئے": "delivery arrive",
    "کب": "when days",
    "دن": "days",
    "kiraya": "charge",
    "kharcha": "charge",
    "charges": "charge",
    "فیس": "charge",
    "چارجز": "charge",
    "مفت": "free",
    "bahar": "outside",
    "bairon": "outside",
    "ملک": "pakistan outside",
    # payments
    "cod": "cash delivery",
    "naqad": "cash",
    "نقد": "cash",
    "کیش": "cash",
    "ادائیگی": "payment",
    "card": "card",
    "کارڈ": "card",
    "wallet": "wallets",
    # orders
    "mansookh": "cancel",
    "منسوخ": "cancel",
    "کینسل": "cancel",
    "pata": "address",
    "پتہ": "address",
    "ایڈریس": "address",
    "kahan": "status tracking",
    "کہاں": "status tracking",
    "track": "tracking",
    "خراب": "damaged",
    "kharab": "damaged",
    "toota": "damaged",
    "tuta": "damaged",
    "ghalat": "wrong",
    "galat": "wrong",
    "غلط": "wrong",
    # care
    "dhona": "wash",
    "dhulai": "wash",
    "دھونا": "wash",
    "دھلائی": "wash",
    "دھوئیں": "wash",
    "دھوئے": "wash",
    "kapre": "fabric",
    "کپڑے": "fabric",
    "istri": "iron",
    "استری": "iron",
    # contact
    "timing": "hours",
    "timings": "hours",
    "open": "hours",
    "khula": "hours",
    "waqt": "hours",
    "اوقات": "hours",
    "insaan": "person",
    "banda": "person",
    "انسان": "person",
    "دکان": "stores",
    "dukaan": "stores",
    "shop": "stores physical",
    "store": "stores physical",
    "outlet": "stores physical",
    "branch": "stores physical",
    "sizes": "size guide chest",
    "chart": "guide chest",
    "measurements": "guide chest",
    "گائیڈ": "guide chest",
    "din": "days",
    "itwar": "sundays",
    "اتوار": "sundays",
    "sunday": "sundays",
    "dino": "days",
    "deducted": "payment taken reversed",
    "charged": "payment taken reversed",
    "kat": "payment taken reversed",
    "katay": "payment taken reversed",
    "کٹ": "payment taken reversed",
    "wear": "unworn",
    "wore": "unworn",
    "worn": "unworn",
    "used": "unworn",
    "visa": "cards payment methods",
    "mastercard": "cards payment methods",
    "فری": "free",
    "ڈیلیوری": "delivery",
    "abroad": "outside pakistan ship",
    "overseas": "outside pakistan ship",
    "international": "outside pakistan ship",
    "internationally": "outside pakistan ship",
    "sale": "sale",
}

_CITIES = [
    "karachi",
    "lahore",
    "islamabad",
    "rawalpindi",
    "multan",
    "faisalabad",
    "peshawar",
    "quetta",
    "hyderabad",
    "sialkot",
    "gujranwala",
    "sukkur",
    "bahawalpur",
    "abbottabad",
]
GLOSSARY.update({city: "city" for city in _CITIES})
# Places abroad: the answer is that the shop only ships inside Pakistan.
_ABROAD = ["london", "uk", "usa", "america", "canada", "dubai", "uae", "saudi", "qatar",
           "australia", "europe", "india", "china"]  # fmt: skip
GLOSSARY.update({place: "outside pakistan ship" for place in _ABROAD})
GLOSSARY.update(
    {
        place: "outside pakistan ship"
        for place in ("امریکہ", "برطانیہ", "لندن", "دبئی", "کینیڈا", "سعودی", "باہر", "یورپ")
    }
)


@dataclass(frozen=True)
class Section:
    id: str  # e.g. "returns#refunds"
    page: str
    heading: str
    text: str


def _slug(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def parse_page(name: str, markdown: str) -> list[Section]:
    sections: list[Section] = []
    page_title = name
    heading: str | None = None
    lines: list[str] = []

    def flush() -> None:
        if heading and any(line.strip() for line in lines):
            text = " ".join(line.strip() for line in lines if line.strip())
            sections.append(Section(f"{name}#{_slug(heading)}", page_title, heading, text))

    for line in markdown.splitlines():
        if line.startswith("# "):
            page_title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            heading, lines = line[3:].strip(), []
        else:
            lines.append(line)
    flush()
    return sections


def load_sections(directory: Path | None = None) -> list[Section]:
    if directory is not None:
        files = sorted(directory.glob("*.md"))
        return [s for f in files for s in parse_page(f.stem, f.read_text(encoding="utf-8"))]
    root = resources.files("support_bot").joinpath("data/policies")
    out: list[Section] = []
    for entry in sorted(root.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".md"):
            out.extend(parse_page(entry.name[:-3], entry.read_text(encoding="utf-8")))
    return out


# Phrases whose meaning is more than their words: "money back" is a refund, while
# "money was deducted" is a payment problem.
PHRASES = {
    "says delivered": "missing lost parcel never arrived",
    "marked delivered": "missing lost parcel never arrived",
    "didn't get": "missing lost parcel never arrived",
    "did not get": "missing lost parcel never arrived",
    "not received": "missing lost parcel never arrived",
    "never received": "missing lost parcel never arrived",
    "pick up": "pickup collect",
    "pick it up": "pickup collect",
    "stain": "damaged wrong item",
    "you sent": "wrong item ordered",
    "sent me": "wrong item ordered",
    "pay online": "card wallet payment methods",
    "online payment": "card wallet payment methods",
    "online hote": "support hours available",
    "kab tak online": "support hours available",
    "before the weekend": "delivery takes working days sundays",
    "jazz cash": "jazzcash",
    "easy paisa": "easypaisa",
    "order no": "order number confirmation sms email",
    "where my package": "tracking track parcel",
    "my package": "parcel",
    "swap for": "exchange different size",
    "exchange ke paise": "exchange second costs",
    "exchange cost": "exchange second costs",
    "exchange fee": "exchange second costs",
    "exchange free": "exchange free",
    "max order": "limit up to",
    "max amount": "limit up to",
    "maximum amount": "limit up to",
    "return after": "return window within",
    "days to return": "return window within",
    "late return": "return window within",
    "removed the tags": "tags attached",
    "came apart": "damaged",
    "but got": "wrong item ordered",
    "dispatch orders": "dispatched within working day",
    "when do you dispatch": "dispatched within working day",
    "when will i receive": "delivery takes working days arrive",
    "when will i get my parcel": "delivery takes working days arrive",
    "if i order today": "delivery takes working days arrive",
    "find my order number": "confirmation sms email",
    "order number kahan": "confirmation sms email",
    "where is my order number": "confirmation sms email",
    "where do i find my order number": "confirmation sms email",
    "آرڈر نمبر کہاں": "confirmation sms email",
    "how do i return": "process steps pickup",
    "how to return": "process steps pickup",
    "how can i return": "process steps pickup",
    "return kaise": "process steps pickup",
    "return ka tareeqa": "process steps pickup",
    "واپسی کیسے": "process steps pickup",
    "return pickup": "process steps pickup",
    "free delivery": "charges free minimum",
    "delivery charge": "charges fee",
    "ڈیلیوری کے پیسے": "charges fee",
    "tracking number": "tracking track",
    "ٹریکنگ نمبر": "tracking track",
    "out of stock": "unavailable stock",
    "colour run": "dye colours separately",
    "color run": "dye colours separately",
    "money back": "refund refunds issued",
    "paisay wapas": "refund refunds issued",
    "paise wapas": "refund refunds issued",
    "پیسے واپس": "refund refunds issued",
}


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


def expand(query: str) -> str:
    """Add the English words for any Urdu or Roman Urdu words in the query."""
    low = query.lower()
    extra = [GLOSSARY[t] for t in _TOKEN.findall(low) if t in GLOSSARY]
    extra += [words for phrase, words in PHRASES.items() if phrase in low]
    return " ".join([query, *extra])


def _stem(token: str) -> str:
    """A light stemmer: plurals, -ing and -ed, a doubled last letter, then a trailing e.

    take/takes/taking, cancel/cancelling/cancelled and ship/shipping all meet.
    """
    if not token.isascii() or len(token) <= 3:
        return token
    if token.endswith("ies") and len(token) > 4:
        token = token[:-3] + "y"
    elif token.endswith(("sses", "shes", "ches", "xes", "zes")):
        token = token[:-2]
    elif token.endswith("s") and not token.endswith(("ss", "us", "is")):
        token = token[:-1]
    if token.endswith("ing") and len(token) > 5:
        token = token[:-3]
    elif token.endswith("ed") and len(token) > 4:
        token = token[:-2]
    if len(token) > 3 and token[-1] == token[-2] and token[-1] not in "aeious":
        token = token[:-1]
    if token.endswith("e") and len(token) > 3:
        token = token[:-1]
    return token


# How customers ask about each section, in their own words: searched, never shown or
# quoted. The policy text says "dispatched within 1 working day"; customers ask "when
# do you send it out?". Roman Urdu and Urdu words are here too, beside the glossary.
HINTS: dict[str, str] = {
    "shipping#delivery-times": "arrive arrives receive reach fast quick dispatch dispatched "
    "send out ship ships weekend monday tuesday wednesday thursday friday saturday "
    "deliver delivery time city sunday holiday pohanchay pohnchega aata aati "
    "پہنچے پہنچےگا",
    "shipping#delivery-charges": "cost price fee charge charges shipping free minimum "
    "abroad international overseas country outside pakistan paise kharcha muft "
    "فیس خرچ مفت پیسے بیرون ملک",
    "shipping#tracking-a-parcel": "track tracking number status where update updating "
    "courier link ٹریکنگ ٹریک",
    "shipping#late-or-missing-parcels": "late lost missing never arrived delayed delay gum kho "
    "der گم کھو دیر",
    "returns#return-window": "return window time limit washed worn used tags cut "
    "unstitched condition rules dhula pehna دھلا",
    "returns#items-that-cannot-be-returned": "sale final sale undergarments underwear "
    "masks mask non returnable cannot cant which items exceptions سیل",
    "returns#how-to-return-an-item": "process steps pickup collect collects start request "
    "tareeqa طریقہ",
    "returns#refunds": "refund refunded money back card wallet bank account cod paisay ریفنڈ",
    "returns#damaged-or-wrong-items": "damaged torn broken defective faulty stain stained "
    "hole wrong colour color size item different mistake photo kharab phata ghalat "
    "خراب پھٹا غلط",
    "exchanges#size-exchanges": "exchange swap change size different bigger smaller "
    "second free badal badalna tabdeel بدل تبدیل",
    "exchanges#size-guide": "size guide chart measurement measurements chest inches fit "
    "small medium large xl xxl xs runs big tight loose which size mera size naap "
    "سائز چارٹ ناپ",
    "exchanges#out-of-stock-sizes": "out of stock unavailable not available sold out "
    "dastiyab nahi khatam ختم دستیاب",
    "payments#payment-methods": "pay payment methods ways accept card credit debit visa "
    "mastercard jazzcash easypaisa bank transfer cod limit maximum ادائیگی",
    "payments#cash-on-delivery": "cash on delivery cod courier rider door refuse refused "
    "card at door naqad کیش",
    "payments#payment-problems": "payment failed deducted charged taken money account "
    "order failed not placed pin otp code card number scam fraud called calling asking "
    "kat katay کٹ",
    "care#lawn-and-cotton": "wash washing machine lawn cotton colour color run bleed fade "
    "dry tumble iron dhona dhoun دھونا",
    "care#khaddar-and-winter-fabrics": "wash khaddar wool winter shawl machine wring shrink "
    "dry flat hand dhona کھدر اون",
    "care#embroidered-and-chiffon-pieces": "embroidered embroidery chiffon dupatta dry clean "
    "steam iron clean saaf کڑھائی شیفون",
    "contact#support-hours": "hours timing timings open close working sunday "
    "support team available auqaat waqt اوقات وقت",
    "contact#talking-to-a-person": "person human agent staff talk speak insaan banda بات",
    "contact#stores": "store stores shop shops outlet branch physical visit address "
    "location dukaan دکان",
    "orders#order-status-meanings": "status mean meaning processing dispatched delivered "
    "cancelled says matlab مطلب",
    "orders#cancelling-an-order": "cancel cancelling cancellation stop کینسل منسوخ",
    "orders#changing-the-delivery-address": "address change delivery address wrong "
    "address edit pata پتہ ایڈریس",
    "orders#order-numbers": "order number find sms email confirmation receipt likha کہاں",
}


# Everyday Roman Urdu words, so the typo fixer leaves them alone ("kitne" is not a typo).
_ROMAN_COMMON = (
    "kitne", "kitna", "kitni", "kahan", "kaise", "kaisay", "kyun", "kab", "kya", "kia",
    "hain", "hoga", "hogi", "hota", "hoti", "karna", "karein", "karun", "karon", "sakta",
    "sakti", "sakte", "chahiye", "chahta", "chahti", "milega", "milegi", "milenge", "mujhe",
    "mera", "meri", "mere", "aapka", "apka", "apki", "tumhara", "hamara", "hamari", "abhi",
    "tak", "wala", "wali", "wale", "dena", "lena", "aaya", "aayi", "aaye", "nahi", "nahin",
    "bhai", "bhi", "agar", "lekin", "magar", "pehle", "baad", "saath", "bohat", "bahut",
    "zyada",
)  # fmt: skip


class PolicySearch:
    """Okapi BM25 over policy sections. The heading counts twice."""

    def __init__(self, sections: list[Section], k1: float = 1.4, b: float = 0.7) -> None:
        self.sections = sections
        self.k1, self.b = k1, b
        docs = [
            f"{s.heading} {s.heading} {s.page} {s.text} {HINTS.get(s.id, '')}" for s in sections
        ]
        self.tf = [Counter(_stem(t) for t in tokenize(d)) for d in docs]
        self.lengths = [sum(c.values()) for c in self.tf]
        self.avg = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        df: Counter[str] = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(docs)
        # Every word a customer might use that the shop knows: for correcting typos.
        known = " ".join([*docs, *GLOSSARY, *GLOSSARY.values(), *PHRASES, *_ROMAN_COMMON])
        self.vocab = set(_TOKEN.findall(known.lower()))
        self.vocab_list = sorted(w for w in self.vocab if w.isascii() and len(w) >= 4)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def correct(self, query: str) -> str:
        """Fix typos the index has never seen ("retun", "delivry", "refnd") by the closest
        word it knows. Short words and words it knows are left alone."""
        out = []
        for word in _TOKEN.findall(query.lower()):
            if len(word) >= 4 and word.isalpha() and word.isascii() and word not in self.vocab:
                close = difflib.get_close_matches(word, self.vocab_list, n=1, cutoff=0.85)
                word = close[0] if close else word
            out.append(word)
        return " ".join(out)

    def search(self, query: str, k: int = 3) -> list[tuple[Section, float]]:
        query = self.correct(query)
        terms = [_stem(t) for t in tokenize(expand(query))]
        scored: list[tuple[int, float]] = []
        for i, (counts, length) in enumerate(zip(self.tf, self.lengths, strict=True)):
            norm = self.k1 * (1 - self.b + self.b * length / self.avg)
            score = 0.0
            for t in terms:
                f = counts.get(t, 0)
                if f:
                    score += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + norm)
            if score > 0:
                scored.append((i, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return [(self.sections[i], round(s, 3)) for i, s in scored[:k]]
