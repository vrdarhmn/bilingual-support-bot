"""An offline stand-in for the model, so the whole app runs with no API key.

It follows simple keyword rules, calls the same tools through the same engine, and
answers from templates in English, Urdu and Roman Urdu. It is deliberately plain: it
exists so the widget, the inbox, the tool rules and the offline evals can be exercised
end to end. Real conversations use Claude (``SB_BACKEND=anthropic``).
"""

from __future__ import annotations

import asyncio
import functools
import itertools
import json
import re
from typing import Any

from . import demo_chat, demo_stylist
from .catalog import COLOURS, FABRICS, URDU_FABRICS, parse_wish
from .language import Lang
from .llm import OnText, TurnResult
from .policies import _CITIES, PolicySearch, _stem, expand, load_sections, tokenize
from .store import Usage
from .tools import is_clear_yes

_ids = itertools.count(1)
_ORDER = re.compile(r"\b(?:rb[\s\-#]*)?(\d{5})\b", re.IGNORECASE)
_LAST4 = re.compile(r"(?<![\d\-])(\d{4})(?!\d)")
# A whole phone number ("0300-0000222", "+92 300 0000222"): its last 4 digits are the ones.
_AMOUNT = re.compile(
    r"\b(?:rs\.?|rupees?|pkr)\s*\d|\d[\d,]*\s*(?:rs|rupees?|pkr)\b|روپے"
    r"|\b(?:for|worth|above|over|under|below|upto|up to|ka|ki|ke)\s+\d[\d,]{2,}"
    r"|\b\d+(?:\.\d+)?\s*k\b",
    re.I,
)
# Words too common to point at one section, even when only one section uses them.
_WEAK = frozenset({"take", "long", "get", "will", "much", "many", "need", "make", "come"})
_FULL_PHONE = re.compile(r"(?:\+?92|0)[\s\-]?3\d{2}[\s\-]?\d{3}[\s\-]?\d{4}")
_LANG_LINE = re.compile(r"reply_language: (.+)")


def _has(text: str, *words: str) -> bool:
    low = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low) for w in words)


PERSON = (
    "person",
    "human",
    "agent",
    "representative",
    "insaan",
    "banda",
    "bande",
    "staff",
    "to someone",
    "to somebody",
    "speak to a",
    "talk to a",
    "real person",
    "kisi se baat",
    "انسان",
    "نمائندہ",
    "ایجنٹ",
    "بندے",
)
RETURN = ("return", "refund", "wapas", "wapis", "wapsi", "واپس", "واپسی", "ریفنڈ", "paisay wapas")
CANCEL = ("cancel", "mansookh", "منسوخ", "کینسل")
ADDRESS = ("address", "pata", "پتہ", "ایڈریس")
EXCHANGE = ("exchange", "badalna", "badal", "tabdeel", "بدل", "تبدیل", "ایکسچینج")
DAMAGED = (
    "stain",
    "you sent",
    "sent me the wrong",
    "came apart",
    "ripped",
    "stained",
    "faulty",
    "defective",
    "but got",
    "but received",
    "not what i ordered",
    "different colour",
    "different color",
    "damaged",
    "broken",
    "torn",
    "wrong item",
    "kharab",
    "phata",
    "ghalat",
    "galat",
    "خراب",
    "غلط",
    "پھٹا",
)
ORDER_WORDS = ("order", "parcel", "track", "status", "kahan", "kab", "آرڈر", "پارسل", "کہاں")
MINE = (
    "my",
    "mine",
    "mera",
    "meri",
    "mere",
    "mujhe",
    "hamara",
    "hamari",
    "میرا",
    "میری",
    "میرے",
    "مجھے",
)
TRACK = ("track my", "track order", "track parcel", "where is my", "where's my", "ٹریک")
# "my order number", "my payment failed": about the shop's rules, not one order's status.
NOT_OWN_ORDER = (
    "order number", "order no", "order #", "deducted", "charged", "payment", "failed", "katay",
    "kat gaye", "کٹ",
    # "will my parcel come on Sunday?" asks about delivery days, not one order.
    "sunday", "friday", "weekend", "holiday", "eid", "itwar", "اتوار", "چھٹی",
)  # fmt: skip
# "Can I return it?" asks what the rules allow; "I want to return it" starts a return.
RULE_QUESTION = (
    "can i", "could i", "can we", "is it possible", "am i allowed", "do you allow",
    "still", "kya main", "kya mein", "kya hum", "sakte hain", "sakta hoon", "sakti hoon",
    "کیا میں", "سکتے ہیں", "سکتا ہوں",
)  # fmt: skip
RETURN_INTENT = (
    "want to return",
    "return my",
    "return the",
    "return this",
    "return it",
    "return karna",
    "return karni",
    "wapas karna",
    "wapas karni",
    "wapis karna",
    "واپس کرنا",
    "واپس کرنی",
    "واپسی کرنی",
    "واپسی کرنا",
    "return karwana",
    "send back my",
)
ARRIVAL = (
    "arrive",
    "when will it",
    "kab aayega",
    "kab ayega",
    "kab aaega",
    "kab milega",
    "pohnchega",
    "where is it",
    "kahan hai",
    "status",
    "کب آئے",
    "کب ملے",
    "کہاں ہے",
)
DECLINE = (
    "no", "nope", "nahi", "nahin", "nai", "mat", "not now", "rehne do", "don't", "dont",
    "cancel", "نہیں", "مت", "رہنے دیں",
)  # fmt: skip
GREETING = (
    "hi", "hello", "hey", "salam", "salaam", "assalam", "assalamualaikum", "aoa",
    "good morning", "good evening", "السلام", "سلام", "ہیلو",
)  # fmt: skip
THANKS = (
    "thanks", "thank you", "thank u", "thx", "shukriya", "shukria", "jazakallah",
    "meharbani", "شکریہ", "مہربانی",
)  # fmt: skip
BYE = ("bye", "goodbye", "khuda hafiz", "allah hafiz", "اللہ حافظ", "خدا حافظ")
CAPABILITIES = (
    "what can you do", "what do you do", "how can you help", "help", "who are you",
    "kya kar sakte", "aap kaun", "ap kon", "aap kon", "kon ho", "kaun ho", "this chat",
    "آپ کیا کر سکتے", "آپ کون", "مدد",
)  # fmt: skip
# Which policy page a question is about, to choose among the search's top results.
TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("returns", (*RETURN, *DAMAGED, "returns", "refunds", "returnable", "واپسی", "send back",
                 "wore", "worn", "phata", "kharab", "ghalat", "پھٹا", "خراب", "غلط")),
    ("shipping", ("deliver", "delivery", "ship", "shipping", "courier", "dubai", "abroad",
                  "international", "outside", "parcel", "parcels", "tracking", "lost",
                  "ڈیلیوری", "ڈلیوری", "پارسل", "ٹریکنگ", "گم")),
    ("payments", ("pay", "payment", "cash", "card", "cards", "visa", "mastercard", "jazzcash",
                  "easypaisa", "cod", "bank transfer", "pin", "deducted", "کیش", "ادائیگی")),
    ("exchanges", ("size", "sizes", "exchange", "xs", "xl", "xxl", "chest", "سائز", "badal")),
    ("care", ("wash", "washing", "iron", "dhona", "dhoun", "dry", "colour", "color", "machine",
              "دھوئیں", "دھونا", "استری")),
    ("contact", ("hours", "timings", "store", "stores", "shop", "shops", "outlet", "outlets",
                 "branch", "branches", "open", "اوقات", "دکان")),
    ("orders", ("cancel", "address", "order number", "dispatched")),
)  # fmt: skip
# A short message after a policy answer that carries on from it: "and khaddar?",
# "what about Multan?", "how long will it take?".
FOLLOW_ON = (
    "and", "aur", "or", "also", "too", "bhi", "what about", "how about", "what if", "even",
    "it", "that", "this", "them", "ye", "yeh", "wo", "woh", "is ka", "us ka", "then",
    "اور", "بھی", "یہ", "وہ",
)  # fmt: skip
# A follow-up that points back at the last answer even when it names a topic of its
# own: "can I iron it?" after khaddar, "agar card se payment ki ho to?" after refunds.
POINTS_BACK = (
    "it", "them", "that one", "this one", "isay", "isko", "usay", "usko", "agar", "what if",
    "and if", "if i", "اسے", "اگر",
)  # fmt: skip
# Words that carry no question on their own: "I have a problem" is just "problem".
FILLER = frozenset(
    [
        "i",
        "im",
        "i'm",
        "have",
        "has",
        "a",
        "an",
        "the",
        "my",
        "me",
        "about",
        "please",
        "pls",
        "plz",
        "is",
        "it",
        "want",
        "to",
        "know",
        "info",
        "information",
        "regarding",
        "ok",
        "okay",
        "there",
        "tell",
        "question",
        "some",
        "any",
        "one",
        "need",
        "with",
        "of",
        "for",
        "mujhe",
        "mera",
        "meri",
        "mere",
        "hai",
        "he",
        "ek",
        "koi",
        "ka",
        "ki",
        "ke",
        "bare",
        "baare",
        "mein",
        "main",
        "kuch",
        "sawal",
        "hain",
        "مجھے",
        "میرا",
        "میری",
        "میرے",
        "ہے",
        "ایک",
        "کوئی",
        "کا",
        "کی",
        "کے",
        "بارے",
        "میں",
        "کچھ",
        "سوال",
        "ہیں",
    ]
)
PROBLEM = (
    "problem",
    "issue",
    "complaint",
    "masla",
    "masala",
    "pareshani",
    "مسئلہ",
    "مسلہ",
    "پریشانی",
    "شکایت",
)
QUESTION = ("question", "query", "sawal", "سوال")
# A topic named with nothing else ("return", "payment issue") is too vague to answer:
# ask which part they mean. A specific word ("Easypaisa", "khaddar") is not vague.
GENERIC = {
    "return": "returns", "returns": "returns", "refund": "returns", "refunds": "returns",
    "wapsi": "returns", "واپسی": "returns",
    "delivery": "shipping", "shipping": "shipping", "parcel": "shipping", "ڈیلیوری": "shipping",
    "size": "exchanges", "sizes": "exchanges", "exchange": "exchanges", "سائز": "exchanges",
    "payment": "payments", "payments": "payments", "pay": "payments", "ادائیگی": "payments",
    "care": "care", "washing": "care", "dhulai": "care",
    "contact": "contact", "hours": "contact", "timings": "contact",
    "order": "orders", "orders": "orders", "آرڈر": "orders",
}  # fmt: skip


def _vague(text: str) -> str | None:
    """The clarifying question to ask, if the message is too vague to answer."""
    if len(text.split()) > 6:
        return None
    words = [w for w in re.findall(r"[\w']+", text.lower()) if w not in FILLER]
    core = [w for w in words if not _has(w, *PROBLEM)]
    problem = len(core) < len(words)
    if not core:
        return "ask_problem" if problem else ("ask_question" if _has(text, *QUESTION) else None)
    if len(core) == 1 and core[0] in GENERIC:
        return "ask_" + GENERIC[core[0]]
    return None


# Things the shop's pages say nothing about: the bot must say so, not quote a policy.
NOT_COVERED = (
    "testimonial", "testimonials",
    "discount code", "promo code", "coupon", "voucher",
    "gift card", "gift cards", "gift voucher", "gift wrap", "gift wrapping", "brands",
    "next sale", "upcoming sale", "sale kab", "restock",
    "pure cotton", "made of", "material", "quality", "custom size", "custom made", "tailor",
    "made to measure", "your phone number", "contact number", "helpline", "whatsapp",
    "instagram", "facebook", "app", "website",
    "weather", "mausam", "owner", "malik", "joke", "essay", "homework",
    "job at", "jobs", "a job", "career", "careers", "hiring", "vacancy", "naukri",
    "get a discount", "bulk discount", "discount if", "wholesale", "password",
    "an account", "create account", "make account", "sign up", "signup", "log in", "login",
    "موسم", "مالک",
)  # fmt: skip
# Words that only mean "not covered" when nothing asks for products.
SOFT_NOT_COVERED = ("website", "app", "material", "made of", "quality", "pure cotton", "brands")
# "How much is the kurta?": product prices live on the product pages, not in the policies.
# (With a policy topic, "how much is delivery?", it is a policy question.)
PRICE = ("price", "prices", "cost", "how much", "kitne ka", "kitne ki", "kitna hai", "قیمت")
# A broad question ("what is your return policy?") gets the two best sections of the page.
BROAD = ("policy", "policies", "rules", "پالیسی", "qawaid")

T: dict[str, dict[Lang, str]] = {
    "need_details": {
        "en": "I can check that for you. Please send your order number (like RB-10421) and the "
        "last 4 digits of the phone number on the order.",
        "ur": "میں آپ کے لیے چیک کر سکتا ہوں۔ براہ کرم اپنا آرڈر نمبر (جیسے RB-10421) اور آرڈر "
        "والے فون نمبر کے آخری 4 ہندسے بھیجیں۔",
        "roman_ur": "Main aap ke liye check kar sakta hoon. Apna order number (jaise RB-10421) "
        "aur order wale phone number ke aakhri 4 digits bhej dein.",
    },
    "need_last4": {
        "en": "Thanks. Please also send the last 4 digits of the phone number on the order.",
        "ur": "شکریہ۔ براہ کرم آرڈر والے فون نمبر کے آخری 4 ہندسے بھی بھیجیں۔",
        "roman_ur": "Shukriya. Order wale phone number ke aakhri 4 digits bhi bhej dein.",
    },
    "need_order": {
        "en": "Thanks. Please also send your order number. It looks like RB-10421.",
        "ur": "شکریہ۔ براہ کرم اپنا آرڈر نمبر بھی بھیجیں، جیسے RB-10421۔",
        "roman_ur": "Shukriya. Apna order number bhi bhej dein, jaise RB-10421.",
    },
    "greeting": {
        "en": "Hi! I can track your order, start a return, and answer questions about "
        "delivery, sizes, payments and fabric care. What can I help with?",
        "ur": "وعلیکم السلام! میں آپ کا آرڈر ٹریک کر سکتا ہوں، واپسی شروع کر سکتا ہوں، اور ڈیلیوری، سائز، "
        "ادائیگی اور کپڑوں کی دیکھ بھال کے سوالوں کے جواب دے سکتا ہوں۔ بتائیے، کیا مدد کروں؟",
        "roman_ur": "Wa alaikum assalam! Main aap ka order track kar sakta hoon, return shuru "
        "kar sakta hoon, aur delivery, size, payment aur kapron ki dekh bhaal ke sawalon ke "
        "jawab de sakta hoon. Bataiye, kya madad karoon?",
    },
    "thanks": {
        "en": "You're welcome! Is there anything else I can help with?",
        "ur": "خوشی ہوئی کہ میں مدد کر سکا! کچھ اور چاہیے تو بتائیے۔",
        "roman_ur": "Koi baat nahi, khushi hui madad kar ke! Kuch aur chahiye to bataiye.",
    },
    "bye": {
        "en": "Goodbye, and thanks for shopping with Rang Bazaar!",
        "ur": "اللہ حافظ! رنگ بازار سے خریداری کا شکریہ۔",
        "roman_ur": "Allah hafiz! Rang Bazaar se shopping ka shukriya.",
    },
    "capabilities": {
        "en": "I can track your order, start a return, and answer questions about delivery, "
        "sizes, exchanges, payments and fabric care. For anything else, I can pass you to a "
        "person on our team. What can I help with?",
        "ur": "میں آپ کا آرڈر ٹریک کر سکتا ہوں، واپسی شروع کر سکتا ہوں، اور ڈیلیوری، سائز، ایکسچینج، ادائیگی "
        "اور کپڑوں کی دیکھ بھال کے سوالوں کے جواب دے سکتا ہوں۔ باقی کاموں کے لیے میں آپ کو ہماری ٹیم سے ملا سکتا ہوں۔ "
        "میں آپ کی کیا مدد کروں؟",
        "roman_ur": "Main aap ka order track kar sakta hoon, return shuru kar sakta hoon, aur "
        "delivery, size, exchange, payment aur kapron ki dekh bhaal ke sawalon ke jawab de "
        "sakta hoon. Baqi kaamon ke liye main aap ko hamari team se mila sakta hoon. Main "
        "aap ki kya madad karoon?",
    },
    "ask_problem": {
        "en": "Sorry to hear that. What's the problem? Is it about an order (where it is, a "
        "return or a damaged item), a payment, or something else? If it's an order, please "
        "send the order number and the last 4 digits of the phone number on the order.",
        "ur": "یہ سن کر افسوس ہوا۔ مسئلہ کیا ہے؟ کیا یہ کسی آرڈر کے بارے میں ہے (آرڈر کہاں ہے، واپسی، "
        "یا خراب چیز)، ادائیگی کے بارے میں، یا کچھ اور؟ اگر آرڈر کی بات ہے تو آرڈر نمبر اور آرڈر "
        "والے فون نمبر کے آخری 4 ہندسے بھیج دیں۔",
        "roman_ur": "Ye sun kar afsos hua. Masla kya hai? Kya ye kisi order ke baare mein hai "
        "(order kahan hai, return, ya kharab cheez), payment ke baare mein, ya kuch aur? Agar "
        "order ki baat hai to order number aur order wale phone number ke aakhri 4 digits "
        "bhej dein.",
    },
    "ask_question": {
        "en": "Of course, go ahead. What would you like to know?",
        "ur": "جی ضرور، پوچھیے۔ آپ کیا جاننا چاہتے ہیں؟",
        "roman_ur": "Ji zaroor, poochiye. Aap kya jaanna chahte hain?",
    },
    "ask_returns": {
        "en": "Would you like to know our return rules, or start a return for one of your "
        "orders? For a return, send the order number and the last 4 digits of the phone "
        "number on the order.",
        "ur": "کیا آپ ہماری واپسی کی شرائط جاننا چاہتے ہیں، یا اپنے کسی آرڈر کی واپسی شروع کرنا "
        "چاہتے ہیں؟ واپسی کے لیے آرڈر نمبر اور فون نمبر کے آخری 4 ہندسے بھیج دیں۔",
        "roman_ur": "Kya aap hamari return ki sharait jaanna chahte hain, ya apne kisi order ka "
        "return shuru karna chahte hain? Return ke liye order number aur phone number ke "
        "aakhri 4 digits bhej dein.",
    },
    "ask_shipping": {
        "en": "What would you like to know about delivery: how long it takes, what it costs, "
        "or where your own parcel is?",
        "ur": "آپ ڈیلیوری کے بارے میں کیا جاننا چاہتے ہیں: کتنے دن لگتے ہیں، کتنا خرچ ہے، یا آپ کا "
        "اپنا پارسل کہاں ہے؟",
        "roman_ur": "Aap delivery ke baare mein kya jaanna chahte hain: kitne din lagte hain, "
        "kitna kharcha hai, ya aap ka apna parcel kahan hai?",
    },
    "ask_exchanges": {
        "en": "Are you looking for our size guide, or do you want to exchange an item for a "
        "different size?",
        "ur": "کیا آپ کو سائز گائیڈ چاہیے، یا آپ کوئی چیز دوسرے سائز سے بدلنا چاہتے ہیں؟",
        "roman_ur": "Kya aap ko size guide chahiye, ya aap koi cheez doosre size se badalna "
        "chahte hain?",
    },
    "ask_payments": {
        "en": "What would you like to know about paying: the ways to pay, cash on delivery, "
        "or a payment that went wrong?",
        "ur": "ادائیگی کے بارے میں آپ کیا جاننا چاہتے ہیں: ادائیگی کے طریقے، کیش آن ڈیلیوری، یا "
        "کوئی ادائیگی جو ٹھیک نہیں ہوئی؟",
        "roman_ur": "Payment ke baare mein aap kya jaanna chahte hain: payment ke tareeqe, cash "
        "on delivery, ya koi payment jo theek nahi hui?",
    },
    "ask_care": {
        "en": "Which fabric would you like care tips for: lawn, khaddar, chiffon or wool?",
        "ur": "آپ کس کپڑے کی دیکھ بھال کے بارے میں جاننا چاہتے ہیں: لان، کھدر، شیفون یا اون؟",
        "roman_ur": "Aap kis kapre ki dekh bhaal ke baare mein jaanna chahte hain: lawn, "
        "khaddar, chiffon ya wool?",
    },
    "ask_contact": {
        "en": "Would you like our support hours, or to talk to a person on our team?",
        "ur": "کیا آپ ہمارے سپورٹ کے اوقات جاننا چاہتے ہیں، یا ہماری ٹیم کے کسی فرد سے بات کرنا "
        "چاہتے ہیں؟",
        "roman_ur": "Kya aap hamare support ke auqaat jaanna chahte hain, ya hamari team ke "
        "kisi fard se baat karna chahte hain?",
    },
    "ask_orders": {
        "en": "Would you like to check where an order is, change it or cancel it? Please send "
        "the order number and the last 4 digits of the phone number on the order.",
        "ur": "کیا آپ کسی آرڈر کا پتا کرنا، اسے بدلنا یا کینسل کرنا چاہتے ہیں؟ آرڈر نمبر اور فون "
        "نمبر کے آخری 4 ہندسے بھیج دیں۔",
        "roman_ur": "Kya aap kisi order ka pata karna, use badalna ya cancel karna chahte "
        "hain? Order number aur phone number ke aakhri 4 digits bhej dein.",
    },
    "draft_kept": {
        "en": "Okay, I haven't submitted the return. If you change your mind, just reply yes.",
        "ur": "ٹھیک ہے، میں نے واپسی جمع نہیں کی۔ اگر ارادہ بدل جائے تو بس ہاں لکھ دیں۔",
        "roman_ur": "Theek hai, maine return submit nahi kiya. Agar irada badal jaye to bas "
        "haan likh dein.",
    },
    "not_verified": {
        "en": "Sorry, I couldn't match those details to an order. Please check the order "
        "number and the last 4 digits of the phone number and try again.",
        "ur": "معذرت، یہ تفصیلات کسی آرڈر سے نہیں مل سکیں۔ براہ کرم آرڈر نمبر اور فون نمبر کے "
        "آخری 4 ہندسے دوبارہ چیک کریں۔",
        "roman_ur": "Maazrat, ye details kisi order se match nahi huin. Order number aur phone "
        "ke aakhri 4 digits dobara check kar ke bhejein.",
    },
    "policy": {
        "en": "Here's what our policy says: “{text}”",
        "ur": "ہماری پالیسی کے مطابق: “{text}”",
        "roman_ur": "Hamari policy ke mutabiq: “{text}”",
    },
    "not_covered": {
        "en": "I don't have that information. I can help with your order and with our "
        "policies on returns and exchanges, delivery, sizes, payments and fabric care; "
        "product prices are on each product. Would you like me to pass your question to a "
        "person on our team?",
        "ur": "میرے پاس اس کی معلومات نہیں ہیں۔ میں آپ کے آرڈر، اور واپسی و تبادلے، ڈیلیوری، "
        "سائز، ادائیگی اور کپڑوں کی دیکھ بھال کی پالیسیوں میں مدد کر سکتا ہوں؛ قیمتیں ہر پروڈکٹ "
        "کے ساتھ لکھی ہیں۔ کیا میں آپ کا سوال ہماری ٹیم تک پہنچا دوں؟",
        "roman_ur": "Mere paas iski maloomat nahi hai. Main aap ke order, aur return, "
        "exchange, delivery, sizes, payment aur kapron ki dekh bhaal ki policies mein madad "
        "kar sakta hoon; qeemat har product ke saath likhi hai. Kya main aap ka sawal hamari "
        "team tak pohncha doon?",
    },
    "no_policy": {
        "en": "Sorry, I couldn't find an answer to that in the shop's information. I can find "
        "you an outfit, track an order, or answer questions about delivery, returns, sizes "
        "and payments. Would you like me to pass your question to a person on our team?",
        "ur": "معذرت، مجھے اس کا جواب دکان کی معلومات میں نہیں ملا۔ میں آپ کے لیے کپڑے ڈھونڈ سکتا ہوں، "
        "آرڈر ٹریک کر سکتا ہوں، یا ڈیلیوری، واپسی، سائز اور ادائیگی کے سوالوں کے جواب دے سکتا ہوں۔ "
        "کیا میں آپ کا سوال ہماری ٹیم تک پہنچا دوں؟",
        "roman_ur": "Maazrat, mujhe is ka jawab shop ki maloomat mein nahi mila. Main aap ke "
        "liye kapre dhoond sakta hoon, order track kar sakta hoon, ya delivery, return, size "
        "aur payment ke sawalon ke jawab de sakta hoon. Kya main aap ka sawal hamari team tak "
        "pohncha doon?",
    },
    "processing": {
        "en": "Hi {name}, order {id} is being packed and will be dispatched within 1 working day.",
        "ur": "{name}، آپ کا آرڈر {id} پیک ہو رہا ہے اور 1 ورکنگ دن میں روانہ ہو جائے گا۔",
        "roman_ur": "{name}, aap ka order {id} pack ho raha hai aur 1 working day mein dispatch "
        "ho jayega.",
    },
    "dispatched": {
        "en": "Hi {name}, order {id} is with {courier} (tracking {tracking}). It should arrive "
        "between {lo} and {hi}.",
        "ur": "{name}، آپ کا آرڈر {id} {courier} کے پاس ہے (ٹریکنگ {tracking})۔ یہ {lo} سے {hi} "
        "کے درمیان پہنچ جانا چاہیے۔",
        "roman_ur": "{name}, aap ka order {id} {courier} ke paas hai (tracking {tracking}). Ye "
        "{lo} aur {hi} ke darmiyan pohanch jana chahiye.",
    },
    "late": {
        "en": "Hi {name}, order {id} is later than expected (it was due by {hi}). I'm passing "
        "this to our team so they can check with {courier}.",
        "ur": "{name}، آپ کا آرڈر {id} تاخیر کا شکار ہے ({hi} تک آنا تھا)۔ میں یہ ہماری ٹیم کو دے "
        "رہا ہوں تاکہ وہ {courier} سے معلوم کریں۔",
        "roman_ur": "{name}, aap ka order {id} late hai ({hi} tak aana tha). Main ye hamari team "
        "ko de raha hoon taake woh {courier} se pata karein.",
    },
    "delivered": {
        "en": "Hi {name}, order {id} was delivered on {delivered}. You have {days} days left "
        "to request a return.",
        "ur": "{name}، آپ کا آرڈر {id} {delivered} کو پہنچا دیا گیا تھا۔ واپسی کی درخواست کے "
        "لیے آپ کے پاس {days} دن باقی ہیں۔",
        "roman_ur": "{name}, aap ka order {id} {delivered} ko deliver ho gaya tha. Return ke "
        "liye aap ke paas {days} din baqi hain.",
    },
    "cancelled": {
        "en": "Hi {name}, order {id} was cancelled, so it won't be sent.",
        "ur": "{name}، آپ کا آرڈر {id} منسوخ ہو چکا ہے، اس لیے یہ نہیں بھیجا جائے گا۔",
        "roman_ur": "{name}, aap ka order {id} cancel ho chuka hai, is liye ye nahi bheja jayega.",
    },
    "which_item": {
        "en": "Thanks {name}. Which item from {id} would you like to return? {items}",
        "ur": "شکریہ {name}۔ آپ {id} میں سے کون سی چیز واپس کرنا چاہتے ہیں؟ {items}",
        "roman_ur": "Shukriya {name}. Aap {id} mein se kaunsi cheez wapas karna chahte hain? "
        "{items}",
    },
    "return_draft": {
        "en": "I've prepared a return for {item} (size {size}). You'll get Rs {refund} back by "
        "{refund_to} after our team checks the item. Reply yes to confirm.",
        "ur": "میں نے {item} (سائز {size}) کی واپسی تیار کر دی ہے۔ آئٹم چیک ہونے کے بعد آپ کو "
        "Rs {refund} {refund_to} کے ذریعے واپس ملیں گے۔ تصدیق کے لیے ہاں لکھیں۔",
        "roman_ur": "Maine {item} (size {size}) ka return tayyar kar diya hai. Item check hone "
        "ke baad aap ko Rs {refund} {refund_to} ke zariye wapas milenge. Confirm karne ke liye "
        "haan likhein.",
    },
    "return_no": {
        "en": "Sorry, this item can't be returned ({why}).",
        "ur": "معذرت، یہ آئٹم واپس نہیں ہو سکتا ({why})۔",
        "roman_ur": "Maazrat, ye item wapas nahi ho sakta ({why}).",
    },
    "return_done": {
        "en": "Done. Your return {rid} is submitted. Our team will approve it and book a "
        "courier pickup within 2 working days.",
        "ur": "ہو گیا۔ آپ کی واپسی {rid} جمع ہو گئی ہے۔ ہماری ٹیم اسے منظور کر کے 2 ورکنگ دن میں "
        "کورئیر پک اپ بک کرے گی۔",
        "roman_ur": "Ho gaya. Aap ka return {rid} submit ho gaya hai. Hamari team isay approve "
        "kar ke 2 working days mein courier pickup book karegi.",
    },
    "return_need_yes": {
        "en": "Just to be sure, please reply yes if you'd like me to submit the return.",
        "ur": "تصدیق کے لیے، اگر آپ واپسی جمع کروانا چاہتے ہیں تو ہاں لکھیں۔",
        "roman_ur": "Confirm karne ke liye, agar aap return submit karwana chahte hain to haan "
        "likhein.",
    },
    "handoff": {
        "en": "I've passed this to a person on our team. They'll reply here during support "
        "hours (10 am to 8 pm, Monday to Saturday).",
        "ur": "میں نے یہ بات ہماری ٹیم کے ایک فرد کو دے دی ہے۔ وہ سپورٹ کے اوقات (صبح 10 سے رات 8، "
        "پیر تا ہفتہ) میں یہیں جواب دیں گے۔",
        "roman_ur": "Maine ye baat hamari team ke ek member ko de di hai. Woh support hours "
        "(subah 10 se raat 8, Monday se Saturday) mein yahin jawab denge.",
    },
    "redacted": {
        "en": "For your safety I removed a {what} from your message. We never need it in chat.",
        "ur": "آپ کی حفاظت کے لیے میں نے آپ کے پیغام سے {what} ہٹا دیا ہے۔ ہمیں چیٹ میں اس کی "
        "کبھی ضرورت نہیں ہوتی۔",
        "roman_ur": "Aap ki hifazat ke liye maine aap ke message se {what} hata diya hai. Hamein "
        "chat mein iski kabhi zaroorat nahi hoti.",
    },
}

LANG_BY_NAME: dict[str, Lang] = {"English": "en", "Urdu in Urdu script": "ur"}


def _lang_of(turn_note: str) -> Lang:
    m = _LANG_LINE.search(turn_note)
    if not m:
        return "en"
    name = m.group(1).strip()
    if name.startswith("Roman"):
        return "roman_ur"
    return LANG_BY_NAME.get(name, "en")


def _tool_use(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_demo_{next(_ids):06d}", "name": name, "input": args}


@functools.cache
def _speller() -> PolicySearch:
    """The policy index, used here only for its typo fixer ("delivry" -> "delivery")."""
    return PolicySearch(load_sections())


def _topic_pages(text: str) -> set[str]:
    """The policy pages a question is about. A city ("shops in Lahore?") points at
    delivery only when no other word names a topic."""
    text = f"{text} {_speller().correct(text)}"

    def pages(q: str) -> set[str]:
        return {page for page, words in TOPICS if _has(f"{q} {expand(q)}", *words)}

    found = pages(" ".join(w for w in text.split() if w.lower().strip("?.,!") not in _CITIES))
    return found or pages(text)


LIMIT = ("limit", "max", "maximum", "upto", "up to", "kitne tak", "kitni raqam", "حد")
# A search score this high means the question and the section share distinctive words.
# Below it, a section is quoted only when the question also names its topic.
MIN_SCORE = 4.0


@functools.cache
def _section_order() -> dict[str, int]:
    """Where each section sits in the policy pages, to quote a broad answer in order."""
    return {s.id: i for i, s in enumerate(load_sections())}


_MONTHS = {
    "en": ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"),
    "ur": ("جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر",
           "نومبر", "دسمبر"),
}  # fmt: skip


def _day(iso: str, lang: Lang) -> str:
    """ "2026-12-16" as people write it: "16 December" (or "16 دسمبر")."""
    try:
        _, month, day = (int(x) for x in str(iso).split("-"))
        return f"{day} {_MONTHS['ur' if lang == 'ur' else 'en'][month - 1]}"
    except (ValueError, IndexError):
        return str(iso)


def _about_the_shop(text: str) -> bool:
    """Does the message name anything the shop deals in: a policy topic, an order, a
    product, an occasion?"""
    if _ORDER.search(text) or not parse_wish(text).is_empty():
        return True
    both = f"{text} {expand(text)}"
    return any(_has(both, *words) for _, words in TOPICS) or _has(
        text, *PERSON, *ORDER_WORDS, *demo_stylist.POLICY
    )


_FABRIC_WORDS = re.compile(
    r"(?<!\w)(?:"
    + "|".join(
        re.escape(w)
        for w in sorted(
            {*FABRICS, *URDU_FABRICS, *(w for ws in COLOURS.values() for w in ws)},
            key=len,
            reverse=True,
        )
    )
    + r")(?!\w)",
    re.IGNORECASE,
)


def _without_fabrics(text: str) -> str:
    """The message without fabric and colour words, unless that leaves nothing."""
    return re.sub(r"\s{2,}", " ", _FABRIC_WORDS.sub("", text)).strip() or text


def _pick_sections(
    query: str, results: list[dict[str, Any]], earlier: str = ""
) -> list[dict[str, Any]]:
    """Choose what to quote from the search's top results, or nothing.

    The search's own ranking leads. A section on the page the question names gets a
    boost ("return kitne din" is about returns, even if "days" matches delivery times),
    and a question about an amount prefers the section that states one in rupees. If no
    section is a confident match, nothing is quoted: the bot says it couldn't find it,
    rather than answer a different question. A broad question ("what is your return
    policy?") gets the first two sections of that page.
    """
    # "cash on delivery" is a way to pay, not a delivery question.
    query = re.sub(r"cash on delivery|کیش آن ڈیلیوری", "cod", query, flags=re.IGNORECASE)
    pages = _topic_pages(query)
    if earlier:
        # "and khaddar?" after a washing question: the topic comes from before. A
        # follow-up with a topic of its own ("agar card se ho to?" after refunds) keeps both.
        earlier = re.sub(r"cash on delivery|کیش آن ڈیلیوری", "cod", earlier, flags=re.I)
        pages |= _topic_pages(earlier)
    # "Rs 30,000", or a question about the limit itself, wants the section with the figure.
    amount = bool(_AMOUNT.search(query)) or _has(query, *LIMIT)

    def on_topic(r: dict[str, Any]) -> bool:
        return r["id"].split("#")[0] in pages

    asked = {_stem(t) for t in tokenize(expand(query))}
    complaint = _has(query, *DAMAGED)

    def fit(r: dict[str, Any]) -> float:
        score = float(r.get("score", MIN_SCORE))
        states_amount = amount and "Rs " in r.get("text", "")
        # The heading names what the customer just asked ("exchange it?" -> Size exchanges).
        named = bool(asked & {_stem(t) for t in tokenize(r["heading"])})
        boost = (1.5 if on_topic(r) else 1.0) * (1.25 if named else 1.0)
        # "You sent size S, I ordered M" is a wrong item, whatever sizes it names.
        if complaint and r["id"] == "returns#damaged-or-wrong-items":
            boost *= 2.0
        return score * boost + (4.0 if states_amount else 0.0)

    best = max(results, key=fit)  # max keeps the search's order among equals
    if float(best.get("score", MIN_SCORE)) < MIN_SCORE and not on_topic(best):
        return []
    if _has(query, *BROAD):
        page = best["id"].split("#")[0]
        order = _section_order()
        same = sorted(
            (r for r in results if r["id"].startswith(page + "#")),
            key=lambda r: order.get(r["id"], 99),
        )
        return same[:2]
    return [best]


class DemoBackend:
    """Rule-based offline model. Stateless: it reads everything it needs from history."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self._customer_turns_cache: list[tuple[str, str]] = []
        self._last_product_search: dict[str, Any] | None = None

    async def run(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText,
    ) -> TurnResult:
        content = self._decide(messages)
        for block in content:
            if block["type"] == "text":
                for word in re.split(r"(\s+)", block["text"]):
                    if word:
                        await on_text(word)
                        if self.delay:
                            await asyncio.sleep(self.delay)
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        return TurnResult(content=content, stop_reason=stop, usage=Usage(), model="demo")

    # -- reading the history -----------------------------------------------------------

    @staticmethod
    def _customer_turns(messages: list[dict[str, Any]]) -> list[tuple[str, str]]:
        """(customer text, turn note) for every customer message, oldest first."""
        out = []
        for m in messages:
            if m["role"] != "user":
                continue
            texts = [b["text"] for b in m["content"] if b.get("type") == "text"]
            note = next((t for t in texts if t.startswith("<turn_context>")), None)
            if note is not None:
                said = " ".join(t for t in texts if not t.startswith("<turn_context>"))
                out.append((said, note))
        return out

    @staticmethod
    def _tool_history(messages: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any], bool]]:
        """(tool name, parsed result, is_error) for every tool call, oldest first."""
        names: dict[str, str] = {}
        out = []
        for m in messages:
            for b in m["content"]:
                if b.get("type") == "tool_use":
                    names[b["id"]] = b["name"]
                elif b.get("type") == "tool_result":
                    try:
                        data = json.loads(b["content"])
                    except (TypeError, ValueError):
                        data = {}
                    out.append((names.get(b["tool_use_id"], "?"), data, bool(b.get("is_error"))))
        return out

    @staticmethod
    def _last_search(messages: list[dict[str, Any]]) -> str | None:
        """The query of the policy search in the previous turn, if that turn ended on one."""
        seen_customer = 0
        for m in reversed(messages):
            if m["role"] == "user" and any(
                b.get("type") == "text" and b["text"].startswith("<turn_context>")
                for b in m["content"]
            ):
                seen_customer += 1
                if seen_customer == 2:
                    return None
            for b in m["content"]:
                if b.get("type") == "tool_use" and seen_customer == 1:
                    if b["name"] == "search_policies":
                        return str(b["input"].get("query", ""))
                    return None
        return None

    # -- deciding ------------------------------------------------------------------------

    def _decide(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        turns = self._customer_turns(messages)
        self._customer_turns_cache = turns
        self._last_query = self._last_search(messages)
        # The query of the search this turn made, when answering its result.
        # The input of the latest product search, to refine it ("cheaper", "in blue?").
        self._last_product_search = next(
            (
                dict(b["input"])
                for m in reversed(messages)
                for b in m["content"]
                if b.get("type") == "tool_use" and b["name"] == "search_products"
            ),
            None,
        )
        self._query_of_search = next(
            (
                str(b["input"].get("query", ""))
                for m in reversed(messages)
                for b in m["content"]
                if b.get("type") == "tool_use" and b["name"] == "search_policies"
            ),
            None,
        )
        text, note = turns[-1] if turns else ("", "")
        # "helo how r u", "plz show me kurtas 4 mehndi": read it in plain words first.
        text = demo_chat.normalise(text)
        # "[card number removed]" is our own note, not the customer's words: it would
        # make "can I pay with my card?" look like a question about cards at the door.
        text = re.sub(r"\[[^\]]*removed\]", " ", text).strip() or text
        lang = _lang_of(note)
        last = messages[-1]
        tools = self._tool_history(messages)
        if any(b.get("type") == "tool_result" for b in last["content"]):
            blocks = self._after_tool(tools[-1], text, lang, tools)
        else:
            blocks = self._first_step(text, note, lang, tools)
        return demo_chat.answer_salam(blocks, text, lang)

    def _first_step(
        self, text: str, note: str, lang: Lang, tools: list[tuple[str, dict[str, Any], bool]]
    ) -> list[dict[str, Any]]:
        verified = [d["order_id"] for n, d, e in tools if n == "lookup_order" and not e]
        drafts = [d["return_id"] for n, d, e in tools if n == "start_return" and not e]
        confirmed = {d["return_id"] for n, d, e in tools if n == "confirm_return" and not e}
        open_draft = next((r for r in reversed(drafts) if r not in confirmed), None)
        prefix = []
        if "removed_from_message:" in note:
            what = note.split("removed_from_message:")[1].split("\n")[0].strip()
            prefix = [{"type": "text", "text": T["redacted"][lang].format(what=what) + " "}]

        if open_draft and is_clear_yes(text):
            return [_tool_use("confirm_return", {"return_id": open_draft})]
        if open_draft and len(text.split()) <= 6 and _has(text, *DECLINE):
            return prefix + [{"type": "text", "text": T["draft_kept"][lang]}]
        if _has(text, *PERSON):
            return prefix + [
                _tool_use(
                    "handoff_to_human",
                    {"reason": "customer_asked", "summary": f"Customer asked for a person: {text}"},
                )
            ]
        for words, reason in (
            (CANCEL, "cancellation"),
            (ADDRESS, "address_change"),
            (EXCHANGE, "exchange"),
            (DAMAGED, "damaged_or_wrong_item"),
        ):
            if _has(text, *words) and (verified or _ORDER.search(text)):
                order = verified[-1] if verified else "RB-" + _ORDER.search(text).group(1)  # type: ignore[union-attr]
                return prefix + [
                    _tool_use(
                        "handoff_to_human",
                        {
                            "reason": reason,
                            "summary": f"{reason.replace('_', ' ')} for {order}: {text}",
                        },
                    )
                ]

        # Only conversation ("helo how r u", "are you a bot?", "thanks!", "this is
        # useless"): answer it as conversation. A message that also asks something real
        # ("hi, what's your return policy?") carries on to the question.
        if (kind := demo_chat.small_talk(text)) and not (
            kind == "off_topic" and _about_the_shop(text)
        ):
            return prefix + [{"type": "text", "text": demo_chat.reply(kind, text, lang)}]

        # Shopping: "mehndi outfit under 6k", "add the second one in M", "my bag". In the
        # middle of an order ("the lawn kurta, it's too big" after a lookup) only a clear
        # shopping request goes to the stylist.
        order_talk = (
            bool(verified)
            and bool(tools)
            and tools[-1][0]
            in (
                "lookup_order",
                "start_return",
            )
        )
        # "Suggest something from your website" is shopping; "can I get a discount if I
        # buy 5?" is still a question the shop's information doesn't answer.
        hard_no = _has(text, *(w for w in NOT_COVERED if w not in SOFT_NOT_COVERED))
        soft_no = _has(text, *SOFT_NOT_COVERED) and not demo_stylist.wants_to_shop(text)
        if (not order_talk or demo_stylist.wants_to_shop(text)) and (
            parse_wish(text).names or not (hard_no or soft_no)
        ):
            step = demo_stylist.first_step(
                text,
                lang,
                tools,
                self._last_product_search,
                _tool_use,
                lambda key: [{"type": "text", "text": demo_stylist.S[key][lang]}],
            )
            if step is not None:
                return prefix + step

        order_m = _ORDER.search(text)
        rest = _ORDER.sub(" ", text)
        if phone := _FULL_PHONE.search(rest):
            rest = re.sub(r"\D", "", phone.group(0))[-4:]
        last4_m = _LAST4.search(rest)
        amount = _AMOUNT.search(text)
        if amount and not order_m:
            last4_m = None  # "what if I order for 5000?" is a price, not phone digits
        if order_m and last4_m:
            return prefix + [
                _tool_use(
                    "lookup_order",
                    {"order_id": "RB-" + order_m.group(1), "phone_last4": last4_m.group(1)},
                )
            ]
        if order_m:
            if "RB-" + order_m.group(1) in verified:
                return prefix + [
                    _tool_use(
                        "lookup_order", {"order_id": "RB-" + order_m.group(1), "phone_last4": ""}
                    )
                ]
            # The digits may have come first: "my phone ends 0222", then "RB-10422".
            for earlier_text in [t for t, _ in self._customer_turns_cache[:-1]][-2:][::-1]:
                if not _ORDER.search(earlier_text) and (m := _LAST4.search(earlier_text)):
                    return prefix + [
                        _tool_use(
                            "lookup_order",
                            {"order_id": "RB-" + order_m.group(1), "phone_last4": m.group(1)},
                        )
                    ]
            return prefix + [{"type": "text", "text": T["need_last4"][lang]}]

        # Just the phone digits ("1874"), answering our question from the last turn: use the
        # order number the customer gave earlier, or ask for it.
        if last4_m and len(text.split()) <= 6:
            before = [t for t, _ in self._customer_turns_cache[:-1]]
            prior = next((m for t in reversed(before) if (m := _ORDER.search(t))), None)
            if prior is None:
                return prefix + [{"type": "text", "text": T["need_order"][lang]}]
            return prefix + [
                _tool_use(
                    "lookup_order",
                    {"order_id": "RB-" + prior.group(1), "phone_last4": last4_m.group(1)},
                )
            ]

        earlier = (
            [t for t, _ in self._customer_turns_cache[:-1]][-1:]
            if self._customer_turns_cache
            else []
        )
        # Is this about the customer's own order, or a general question about the shop?
        # "When will I get my refund?" and "store kahan hai?" are general: answer from the
        # policies. "Where is my order?" and "I want to return the kurta" need the order.
        own_order = (
            _has(text, *MINE)
            and _has(text, *ORDER_WORDS)
            and not _has(text, *NOT_OWN_ORDER)
            and not amount
        ) or _has(text, *TRACK)
        # Carrying on from "return RB-10421 0121" with "the dupatta".
        # Once the order is verified, "can I return the kurta?" is starting the return.
        asks_rule = (
            _has(text, *RULE_QUESTION) and not _has(text, "want to", "karna hai") and not verified
        )
        own_return = (_has(text, *RETURN_INTENT) and not asks_rule) or (
            bool(earlier) and _has(earlier[0], *RETURN) and bool(verified) and not drafts
        )
        if own_return and verified:
            return prefix + [
                _tool_use("lookup_order", {"order_id": verified[-1], "phone_last4": ""})
            ]
        if verified and (own_order or _has(text, *ARRIVAL)):
            return prefix + [
                _tool_use("lookup_order", {"order_id": verified[-1], "phone_last4": ""})
            ]
        if own_return or own_order:
            return prefix + [{"type": "text", "text": T["need_details"][lang]}]
        topics = [page for page, words in TOPICS if _has(f"{text} {expand(text)}", *words)]
        before = [t for t, _ in self._customer_turns_cache[:-1]]
        last_query = self._last_query or (before[-1] if before and _vague(before[-1]) else None)
        # A follow-up to the last answer is searched together with what came before.
        # A follow-up that names its own topic ("and when do I get my money back?") is
        # searched on its own, so the earlier question's words don't outweigh it.
        points_back = _has(text, *POINTS_BACK)
        if (
            last_query
            and len(text.split()) <= 9
            and (not topics or points_back)
            and not _vague(text)
        ):
            return prefix + [_tool_use("search_policies", {"query": f"{last_query} | {text}"})]
        # Too vague to answer ("return", "I have a problem"): ask what they mean.
        if ask := _vague(text):
            return prefix + [{"type": "text", "text": T[ask][lang]}]
        product_price = _has(text, *PRICE) and not any(
            _has(f"{text} {expand(text)}", *words) for _, words in TOPICS
        )
        sums = re.search(r"\d\s*[-+*/x×÷]\s*\d", text) and not _AMOUNT.search(text)
        if _has(text, *NOT_COVERED) or product_price or sums:
            return prefix + [{"type": "text", "text": T["not_covered"][lang]}]
        # "Can I return the lawn kurta?" is about returns: the fabric and colour would
        # otherwise pull in how to wash lawn. Only a care question keeps them.
        if topics and "care" not in topics:
            text = _without_fabrics(text)
        return prefix + [_tool_use("search_policies", {"query": text})]

    def _after_tool(
        self,
        latest: tuple[str, dict[str, Any], bool],
        text: str,
        lang: Lang,
        tools: list[tuple[str, dict[str, Any], bool]],
    ) -> list[dict[str, Any]]:
        name, data, err = latest

        def say(key: str, **kw: Any) -> list[dict[str, Any]]:
            return [{"type": "text", "text": T[key][lang].format(**kw)}]

        if (words := demo_stylist.after_tool(name, data, err, lang, text)) is not None:
            return [{"type": "text", "text": words}]
        if name == "search_policies":
            results = data.get("results") or []
            earlier = (self._query_of_search or "").rpartition(" | ")[0]
            picked = _pick_sections(text, results, earlier) if results else []
            if not picked:
                if not _about_the_shop(text) and len(text.split()) <= 5:
                    return [{"type": "text", "text": demo_chat.reply("unclear", text, lang)}]
                return say("no_policy")
            return say("policy", text=" ".join(r["text"] for r in picked))

        if name == "lookup_order":
            if err and data.get("error") == "locked":
                return [
                    _tool_use(
                        "handoff_to_human",
                        {
                            "reason": "verification_locked",
                            "summary": "Customer could not verify an order after several tries.",
                        },
                    )
                ]
            if err:
                return say("not_verified")
            kw = {"name": data["first_name"], "id": data["order_id"]}
            turns = self._customer_turns_cache
            asked = _has(text, *RETURN) or (len(turns) > 1 and _has(turns[-2][0], *RETURN))
            if asked and data["status"] == "delivered":
                named = [
                    i
                    for i in data["items"]
                    if _has(
                        text,
                        i["sku"].lower(),
                        *[w for w in i["name"].lower().split(",")[0].split() if len(w) > 3],
                    )
                ]
                if not named and len(data["items"]) > 1:
                    names = "; ".join(i["name"] for i in data["items"])
                    return say("which_item", items=names, **kw)
                item = named[0] if named else data["items"][0]
                return [
                    _tool_use(
                        "start_return",
                        {"order_id": data["order_id"], "sku": item["sku"], "reason": text[:200]},
                    )
                ]
            status = data["status"]
            if status == "dispatched":
                lo, hi = (_day(d, lang) for d in data["expected_delivery_between"])
                kw.update(
                    courier=data.get("courier", ""),
                    tracking=data.get("tracking_number", ""),
                    lo=lo,
                    hi=hi,
                )
                if data.get("late"):
                    return say("late", **kw) + [
                        _tool_use(
                            "handoff_to_human",
                            {
                                "reason": "missing_parcel",
                                "summary": f"{data['order_id']} is past its delivery window ({hi}).",
                            },
                        )
                    ]
                return say("dispatched", **kw)
            if status == "delivered":
                return say(
                    "delivered",
                    delivered=_day(data["delivered_on"], lang),
                    days=data["return_window_days_left"],
                    **kw,
                )
            return say(status, **kw)

        if name == "start_return":
            if err:
                return say("return_no", why=data.get("error", "").replace("_", " "))
            return say(
                "return_draft",
                item=data["item"],
                size=data["size"],
                refund=f"{data['refund_rs']:,}",
                refund_to=data["refund_to"],
            )

        if name == "confirm_return":
            if err:
                return say("return_need_yes")
            return say("return_done", rid=data["return_id"])

        if name == "handoff_to_human":
            return say("handoff")
        return say("no_policy")
