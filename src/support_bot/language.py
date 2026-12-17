"""Tell English, Urdu (Arabic script) and Roman Urdu (Urdu in Latin letters) apart.

Roman Urdu is how most people in Pakistan type Urdu on a phone: "mera order kab
aayega?". It shares an alphabet with English, so script alone can't separate the
two. The detector counts common Roman Urdu function words and verb endings
against common English words, and falls back to the conversation's last
language when a message carries no signal ("ok", "RB-10421", "thanks").
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Lang = Literal["en", "ur", "roman_ur"]

LANG_NAMES: dict[Lang, str] = {
    "en": "English",
    "ur": "Urdu in Urdu script",
    "roman_ur": "Roman Urdu (Urdu written in Latin letters)",
}

_ARABIC_SCRIPT = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"[a-z']+")

# Words that are common in Roman Urdu and rare in English. Words that are also
# English ("me", "to", "hi", "is", "so") are left out on purpose.
_ROMAN_URDU = frozenset(
    [
        "pehla",
        "pehli",
        "wala",
        "wali",
        "wale",
        "daal",
        "dalo",
        "daalo",
        "dikhao",
        "dikhaao",
        "dikha",
        "dikhayein",
        "kuch",
        "koi",
        "rang",
        "doosra",
        "dusra",
        "doosri",
        "dusri",
        "teesra",
        "teesri",
        "agla",
        "agli",
        "lelo",
        "sasta",
        "sasti",
        "saste",
        "mehnga",
        "mehngi",
        "peela",
        "peeli",
        "laal",
        "hara",
        "hari",
        "neela",
        "neeli",
        "kala",
        "kaali",
        "safed",
        "gulabi",
        "kapra",
        "kapre",
        "kapray",
        "jora",
        "joda",
        "behtar",
        "bataiye",
        "hai",
        "hain",
        "hy",
        "hn",
        "ha",
        "tha",
        "thi",
        "thay",
        "thy",
        "ho",
        "hoga",
        "hogi",
        "honge",
        "hua",
        "hui",
        "hue",
        "kya",
        "kia",
        "kyun",
        "kyon",
        "kyu",
        "kab",
        "kahan",
        "kidhar",
        "kaise",
        "kese",
        "kaisay",
        "kitna",
        "kitne",
        "kitni",
        "kon",
        "kaun",
        "konsa",
        "mera",
        "meri",
        "mere",
        "mujhe",
        "mujhy",
        "muje",
        "hum",
        "hamara",
        "hamari",
        "humara",
        "aap",
        "ap",
        "apka",
        "apki",
        "apne",
        "apna",
        "tum",
        "tumhara",
        "yeh",
        "ye",
        "woh",
        "wo",
        "vo",
        "unka",
        "unki",
        "inka",
        "inki",
        "nahi",
        "nahin",
        "nai",
        "nahi'n",
        "mat",
        "na",
        "ka",
        "ki",
        "ke",
        "ko",
        "se",
        "mein",
        "main",
        "mai",
        "par",
        "pe",
        "tak",
        "bhi",
        "sirf",
        "abhi",
        "phir",
        "aur",
        "ya",
        "lekin",
        "magar",
        "karna",
        "karo",
        "karein",
        "karen",
        "kar",
        "karta",
        "karti",
        "kardo",
        "kardein",
        "kiya",
        "kiye",
        "krna",
        "krdo",
        "chahiye",
        "chahye",
        "chahta",
        "chahti",
        "chahte",
        "batao",
        "bataen",
        "bataein",
        "btao",
        "bata",
        "batayein",
        "dekho",
        "dekhein",
        "bhejo",
        "bhej",
        "bhejein",
        "aayega",
        "ayega",
        "aaega",
        "aaye",
        "aya",
        "aaya",
        "ayi",
        "aayi",
        "aye",
        "pohncha",
        "pohnchi",
        "pohnchega",
        "pohanch",
        "milega",
        "mila",
        "mili",
        "wapas",
        "wapis",
        "wapsi",
        "badalna",
        "badal",
        "badli",
        "tabdeel",
        "paisay",
        "paise",
        "pese",
        "paisa",
        "rupay",
        "rupaye",
        "bhai",
        "behen",
        "baji",
        "sahab",
        "jee",
        "ji",
        "shukriya",
        "meharbani",
        "acha",
        "accha",
        "theek",
        "thik",
        "han",
        "haan",
        "jaldi",
        "din",
        "dino",
        "ghante",
        "hafta",
    ]
)

# Common English words. Words that also occur in Roman Urdu are left out.
_ENGLISH = frozenset(
    [
        "the",
        "a",
        "an",
        "and",
        "or",
        "but",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "am",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "i",
        "you",
        "he",
        "she",
        "we",
        "they",
        "it",
        "my",
        "your",
        "our",
        "their",
        "his",
        "her",
        "its",
        "me",
        "us",
        "them",
        "what",
        "when",
        "where",
        "why",
        "how",
        "which",
        "who",
        "whom",
        "whose",
        "can",
        "could",
        "will",
        "would",
        "should",
        "shall",
        "may",
        "might",
        "must",
        "not",
        "no",
        "yes",
        "please",
        "thanks",
        "thank",
        "hello",
        "of",
        "in",
        "on",
        "at",
        "for",
        "from",
        "with",
        "without",
        "about",
        "into",
        "over",
        "after",
        "before",
        "this",
        "that",
        "these",
        "those",
        "there",
        "here",
        "order",
        "orders",
        "delivery",
        "deliver",
        "arrive",
        "arrived",
        "return",
        "refund",
        "exchange",
        "size",
        "want",
        "need",
        "get",
        "got",
        "send",
        "sent",
        "cancel",
        "change",
        "track",
        "tracking",
        "status",
        "long",
        "many",
        "much",
        "soon",
        "still",
        "yet",
        "already",
        "just",
        "only",
        "also",
    ]
)
# Product and shop words used in both languages carry no signal.
_NEUTRAL = frozenset(
    [
        "order",
        "delivery",
        "return",
        "refund",
        "exchange",
        "size",
        "cancel",
        "status",
        "track",
        "tracking",
    ]
)


@dataclass(frozen=True)
class Detection:
    lang: Lang
    confidence: float  # 0 to 1; low means "no real signal, use the previous language"
    roman_hits: int = 0
    english_hits: int = 0


def detect(text: str) -> Detection:
    arabic = len(_ARABIC_SCRIPT.findall(text))
    latin = len(_LATIN_LETTER.findall(text))
    if arabic and arabic >= 0.3 * (arabic + latin):
        return Detection("ur", min(1.0, 0.5 + arabic / (arabic + latin) / 2))

    words = _WORD.findall(text.lower())
    roman = sum(1 for w in words if w in _ROMAN_URDU)
    english = sum(1 for w in words if w in _ENGLISH and w not in _NEUTRAL)
    if roman == 0 and english == 0:
        return Detection("en", 0.0)
    if roman > english or (roman >= 2 and roman * 2 >= english):
        conf = roman / (roman + english)
        return Detection("roman_ur", round(conf, 2), roman, english)
    conf = english / (roman + english)
    return Detection("en", round(conf, 2), roman, english)


def choose_reply_language(text: str, previous: Lang | None) -> Lang:
    """The language to reply in: the message's own, unless it carries no signal."""
    d = detect(text)
    if d.lang == "ur":
        return "ur"
    # No signal ("ok", an order number) or a mixed message ("thanks bhai"):
    # keep the language the conversation is already in.
    if previous and d.confidence < 0.6:
        return previous
    # Very short English replies ("ok", "thanks", "yes") are common in Urdu and Roman Urdu
    # chats too, so they don't switch the conversation to English on their own.
    if previous and d.lang == "en" and d.english_hits + d.roman_hits <= 2:
        return previous
    return d.lang
