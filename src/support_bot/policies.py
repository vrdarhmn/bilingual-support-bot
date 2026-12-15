"""The shop's policy pages, split into sections and searchable in three languages.

The model is asked to search in English, but customers' own words often reach the
search too, so a small glossary maps common Urdu and Roman Urdu words onto the
English terms the policy pages use.
"""

from __future__ import annotations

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
GLOSSARY.update({city: "delivery times city" for city in _CITIES})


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


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOPWORDS]


def expand(query: str) -> str:
    """Add the English words for any Urdu or Roman Urdu words in the query."""
    extra = [GLOSSARY[t] for t in _TOKEN.findall(query.lower()) if t in GLOSSARY]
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


class PolicySearch:
    """Okapi BM25 over policy sections. The heading counts twice."""

    def __init__(self, sections: list[Section], k1: float = 1.4, b: float = 0.7) -> None:
        self.sections = sections
        self.k1, self.b = k1, b
        docs = [f"{s.heading} {s.heading} {s.page} {s.text}" for s in sections]
        self.tf = [Counter(_stem(t) for t in tokenize(d)) for d in docs]
        self.lengths = [sum(c.values()) for c in self.tf]
        self.avg = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        df: Counter[str] = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 3) -> list[tuple[Section, float]]:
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
