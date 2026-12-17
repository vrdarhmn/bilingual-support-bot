"""The offline demo model's shopping stylist: keyword rules that call the same stylist
tools Claude uses (search_products, add_to_bag, remove_from_bag, view_bag).

``first_step`` decides whether a customer message is a shopping request and which tool
to call; ``after_tool`` turns the tool's result into a short reply in English, Urdu or
Roman Urdu. The product cards themselves are drawn by the chat from the tool result, so
the words only need to say why these pieces, and what to do next.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from . import catalog
from .catalog import Product, parse_wish
from .language import Lang

ToolUse = Callable[[str, dict[str, Any]], dict[str, Any]]
History = list[tuple[str, dict[str, Any], bool]]


def _has(text: str, *words: str) -> bool:
    low = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low) for w in words)


# --- what the customer is doing ---------------------------------------------------------

# Words that ask to see products. "Show me", "suggest", "chahiye", "dikhao".
SHOP_CUE = (
    "show me", "show", "suggest", "suggestion", "recommend", "looking for", "look for",
    "i need", "need a", "need an", "need something", "want a", "want an", "want something",
    "outfit", "wear", "wearing", "to wear", "buy", "shop", "shopping", "gift", "present",
    "do you have", "have any", "got any", "in stock", "available", "price of", "how much is",
    "how much does", "kitne ka", "kitne ki", "kitne mein", "qeemat", "chahiye", "chahye",
    "dikhao", "dikhayein", "dikha do", "pehnu", "pehnoon", "pehnne", "pehen", "milega",
    "milegi", "milta", "milti", "kuch acha", "kuch achha", "options", "collection",
    "best seller", "best sellers", "bestseller", "best selling", "popular", "reviews",
    "ratings", "what do you sell", "what products", "your products", "new arrivals",
    "چاہیے", "دکھائیں", "دکھاؤ", "پہنوں", "تحفہ", "قیمت",
)  # fmt: skip
# Words that make it a question about the shop's rules, not about products.
POLICY = (
    "return", "returns", "refund", "exchange", "exchanges", "deliver", "delivery",
    "deliveries", "shipping", "ship", "payments", "policies", "cancellation",
    "wash", "washing", "iron", "dry clean", "cancel", "policy", "payment", "pay", "cod",
    "track", "tracking", "size guide", "size chart", "chest", "measurement", "measurements",
    "dispatch", "courier", "parcel", "refunds", "واپسی", "ڈیلیوری", "دھو", "ریفنڈ",
    "wapas", "wapsi", "dhona", "dhoun", "sizes do you",
    # caring for what they bought
    "clean", "cleaning", "care", "dhoyen", "dhoye", "dhulai", "saaf", "istri", "stain",
    "صاف", "استری", "واپس",
    # something wrong with an order, or changing it
    "received", "receive", "damaged", "torn", "faulty", "defective", "wrong", "my order",
    "order status", "badal", "badalna", "badalni", "change the size", "تبدیل",
    # fit and size help
    "run small", "run big", "runs small", "runs big", "run large", "fit", "fitting",
    "xxl", "3xl", "plus size", "سائز چارٹ", "سائز گائیڈ",
    # the shop itself
    "store", "stores", "branch", "outlet", "visit", "physical", "location", "address",
    "loyalty", "points", "membership", "bank transfer", "jazzcash", "easypaisa", "card",
    "support", "hours", "timing", "timings", "open", "contact", "whatsapp", "email",
    "charge", "charges", "fee", "coupon", "promo", "voucher", "discount code",
    "do you work", "you work on", "are you open", "working days", "sunday", "holiday",
    "holidays",
)  # fmt: skip
# Words that clearly start shopping, when nothing else says what for.
STRONG_CUE = (
    "buy", "shopping", "looking for", "recommend", "suggest", "outfit", "gift", "present",
    "need something", "want something", "something to wear", "kuch acha", "kuch achha",
    "kuch lena", "khareedna", "kharidna", "chahiye", "chahye", "خریدنا", "چاہیے", "تحفہ",
)  # fmt: skip
# Asked about, but not something the catalog can answer.
NOT_SOLD = (
    "shoes", "shoe", "sandals", "heels", "jeans", "saree", "sari", "jewellery", "jewelry",
    "bedsheet", "bedsheets", "perfume", "makeup", "kids", "children", "baby", "abaya",
    "hijab", "socks", "watch", "watches", "sarees", "saris", "abayas", "hijabs", "perfumes",
    "جوتے", "جیولری",
)  # fmt: skip
VIEW_BAG = (
    "my bag", "my cart", "my basket", "the bag", "the cart", "in my bag", "in the bag",
    "view bag", "show bag", "checkout", "check out", "bag mein", "bag me", "cart mein",
    "bag dikhao", "basket", "بیگ", "کارٹ",
)  # fmt: skip
ADD = (
    "add", "i'll take", "i will take", "ill take", "take it", "take the", "buy it",
    "buy this", "buy the", "i want this", "i want the", "i'll buy", "le lo", "lelo",
    "le leti", "le lunga", "le loon", "le lungi", "daal do", "dal do", "daal den",
    "khareed", "kharid", "order it", "put it", "ڈال دیں", "ڈال دو", "لے لو", "خرید",
)  # fmt: skip
REMOVE = (
    "remove", "delete", "take out", "take off", "nikal", "nikaal", "hata do", "hatao",
    "hata den", "نکال", "ہٹا",
)  # fmt: skip
COMPARE = (
    "compare", "comparison", "difference", "which is better", "which one is better",
    "which should i", "fark", "farq", "behtar", "konsa acha", "kaun sa acha", "موازنہ", "فرق",
)  # fmt: skip
MORE = (
    "show more", "more options", "more", "others", "other options", "something else",
    "aur dikhao", "aur", "baqi", "aur options", "مزید", "اور دکھائیں",
)  # fmt: skip
OTHER_COLOUR = (
    "other colour", "other color", "other colours", "other colors", "another colour",
    "another color", "different colour", "different color", "different colours",
    "other shades", "koi aur colour", "koi aur color", "koi aur rang", "aur colour",
    "aur color", "aur rang", "doosra rang", "dusra rang", "kisi aur rang", "کوئی اور رنگ",
    "اور رنگ", "دوسرا رنگ",
)  # fmt: skip
_COLOUR_WORDS = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w) for ws in catalog.COLOURS.values() for w in ws)
    + r")(?!\w)", re.IGNORECASE,
)  # fmt: skip
CHEAPER = (
    "cheaper", "less expensive", "lower price", "lower budget", "too expensive", "costly",
    "sasta", "sasti", "saste", "kam qeemat", "mehnga", "mehngi", "سستا", "سستی", "مہنگا",
)  # fmt: skip
ORDINALS = {
    0: ("first", "1st", "pehla", "pehli", "pehle", "پہلا", "پہلی", "number 1", "no 1"),
    1: ("second", "2nd", "doosra", "dusra", "doosri", "dusri", "دوسرا", "دوسری", "number 2"),
    2: ("third", "3rd", "teesra", "tesra", "teesri", "تیسرا", "تیسری", "number 3"),
    3: ("fourth", "4th", "chautha", "chothi", "چوتھا", "چوتھی", "number 4"),
    -1: ("last one", "last", "aakhri", "akhri", "آخری"),
}
THIS = ("this", "it", "that", "this one", "that one", "ye", "yeh", "isay", "isko", "wo",
        "woh", "یہ", "اسے", "وہ")  # fmt: skip
_SIZE_ALONE = re.compile(
    r"^\s*(?:size\s*)?(xs|s|m|l|xl)\s*(?:size|please|pls|wala|wali)?[.!]?\s*$", re.I
)  # noqa: E501
_SIZE_WORD = {"small": "S", "medium": "M", "large": "L", "extra large": "XL",
              "extra small": "XS"}  # fmt: skip


def _size_in(text: str) -> str:
    if m := _SIZE_ALONE.match(text):
        return m.group(1).upper()
    wish = parse_wish(text)
    if wish.size:
        return wish.size
    for phrase, size in sorted(_SIZE_WORD.items(), key=lambda x: -len(x[0])):
        if _has(text, phrase):
            return size
    return ""


# --- what was shown before --------------------------------------------------------------


def _last(history: History, name: str) -> tuple[dict[str, Any], bool] | None:
    for tool, data, err in reversed(history):
        if tool == name:
            return data, err
    return None


def _shown(history: History) -> list[str]:
    """Ids of the products the last search showed, in order."""
    for tool, data, err in reversed(history):
        if tool == "search_products" and not err and data.get("results"):
            return [r["id"] for r in data["results"]]
    return []


def _resolve(text: str, history: History) -> Product | None:
    """The product the customer means: one they named, "the second one", or "this"."""
    wish = parse_wish(text)
    shown = _shown(history)
    if len(wish.names) == 1:
        return catalog.by_id(next(iter(wish.names)))
    if wish.names and shown:
        for pid in shown:
            if pid in wish.names:
                return catalog.by_id(pid)
    if pick := _by_price_or_rating(text, shown):
        return pick
    for index, words in ORDINALS.items():
        if _has(text, *words) and shown and (index == -1 or index < len(shown)):
            return catalog.by_id(shown[index])
    if len(shown) == 1 and _has(text, *THIS):
        return catalog.by_id(shown[0])
    return None


# "The cheaper one" after a compare means one of the two compared; "the cheapest" means
# any of the pieces shown.
_PICK = {
    ("min", "price", 2): ("cheaper one", "the cheaper", "less expensive one", "sasta wala",
                          "sasti wali", "سستا والا", "سستی والی"),
    ("max", "price", 2): ("expensive one", "pricier one", "the pricier", "mehnga wala",
                          "mehngi wali", "مہنگا والا", "مہنگی والی"),
    ("max", "rating", 2): ("better rated", "higher rated", "rated higher"),
    ("min", "price", 0): ("cheapest one", "the cheapest", "sab se sasta", "sabse sasta",
                          "sab se sasti", "sabse sasti", "سب سے سستا", "سب سے سستی"),
    ("max", "price", 0): ("most expensive", "sab se mehnga", "sabse mehnga", "سب سے مہنگا"),
    ("max", "rating", 0): ("best rated", "highest rated", "top rated"),
}  # fmt: skip


def _by_price_or_rating(text: str, shown: list[str]) -> Product | None:
    for (way, key, among), words in _PICK.items():
        if _has(text, *words):
            pool = [p for pid in shown[: among or None] if (p := catalog.by_id(pid))]
            if len(pool) < 2:
                return None
            pick = min if way == "min" else max
            return pick(pool, key=lambda p: p.price if key == "price" else p.rating)
    return None


def _last_added(history: History) -> Product | None:
    for tool, data, err in reversed(history):
        if tool == "add_to_bag" and not err and data.get("added"):
            return catalog.by_id(data["added"]["id"])
    return None


def _waiting_for_size(history: History) -> Product | None:
    """The product we asked a size for, if the last thing that happened was that."""
    if not history:
        return None
    tool, data, err = history[-1]
    if tool == "add_to_bag" and err and data.get("error") in ("size_needed", "size_out_of_stock"):
        name = data.get("product", "")
        return next((p for p in catalog.load_catalog() if p.name == name), None)
    return None


# --- deciding ----------------------------------------------------------------------------


def first_step(
    text: str,
    lang: Lang,
    history: History,
    last_search: dict[str, Any] | None,
    tool_use: ToolUse,
    say: Callable[[str], list[dict[str, Any]]],
) -> list[dict[str, Any]] | None:
    """The stylist's move for this message, or None if it isn't about shopping.

    ``last_search`` is the input of the previous search_products call in this chat.
    """
    words = len(text.split())
    if (product := _waiting_for_size(history)) and (size := _size_in(text)):
        return [tool_use("add_to_bag", {"product_id": product.id, "size": size, "quantity": 1})]
    if _has(text, *VIEW_BAG) and not _has(text, *ADD, *REMOVE, *POLICY) and words <= 10:
        return [tool_use("view_bag", {})]
    if _has(text, *REMOVE):
        product = _resolve(text, history)
        if product is None and _has(text, *THIS):
            product = _last_added(history)
        if product is not None:
            return [tool_use("remove_from_bag", {"product_id": product.id})]
        if _has(text, *THIS) and words <= 6:
            # "Remove it" with nothing to point at: show the bag, each line has a remove.
            return [tool_use("view_bag", {})]
    if _has(text, *ADD) or (_shown(history) and _size_in(text) and words <= 6
                            and _resolve(text, history)):  # fmt: skip
        product = _resolve(text, history)
        if product is None and _shown(history):
            return say("which_one")
        if product is not None:
            # "add it" after asking for size M: the size they asked for still stands.
            asked = str((last_search or {}).get("size", ""))
            size = "" if product.one_size else _size_in(text) or asked
            return [tool_use("add_to_bag", {"product_id": product.id, "size": size, "quantity": 1})]
    shown = _shown(history)
    if _has(text, *COMPARE) and len(shown) >= 2:
        return [{"type": "text", "text": compare(history, lang)}]
    # Following on from the last search: "show more", "something cheaper", "in blue?".
    if last_search and words <= 8 and not _has(text, *POLICY):
        last_search = {"exclude_ids": [], **last_search}
        query = str(last_search.get("query", ""))
        if _has(text, *OTHER_COLOUR) and not parse_wish(text).colours:
            # "Koi aur colour?": the same request in other colours, leaving out what was
            # already shown.
            return [tool_use("search_products", {**last_search, "query": _COLOUR_WORDS.sub(
                " ", query).strip() or query, "skip": 0, "exclude_ids": shown})]  # fmt: skip
        if _has(text, *CHEAPER):
            prices = [p.price for pid in shown if (p := catalog.by_id(pid))]
            budget = min(prices) - 1 if prices else 0
            return [tool_use("search_products", {"query": query, "max_price": budget,
                                                 "size": "", "skip": 0,
                                                 "exclude_ids": []})]  # fmt: skip
        if _has(text, *MORE) and not parse_wish(text).describe():
            skip = int(last_search.get("skip", 0)) + 4
            return [tool_use("search_products", {**last_search, "skip": skip})]
        extra = parse_wish(text)
        # Its own occasion or kind of piece makes it a new request, not a refinement.
        fresh = extra.occasions or extra.categories or extra.names
        if not fresh and (extra.colours or extra.size or extra.fabrics or extra.max_price
                          or extra.who):  # fmt: skip
            return [tool_use("search_products", _search_args(f"{query} {text}"))]
    # A new shopping request.
    wish = parse_wish(text)
    cue = _has(text, *SHOP_CUE)
    if _has(text, *NOT_SOLD) and (cue or words <= 8):
        return say("not_sold")
    asks_rules = _has(text, *POLICY)
    # "How do I wash a khaddar shawl?" names a product but asks a rule: the rule wins,
    # unless they also ask to see things ("show me a wedding kurta, with free delivery").
    if asks_rules and not (cue and (wish.occasions or wish.who or wish.colours)):
        return None
    if wish.names or wish.popular or wish.occasions or wish.categories or wish.sale:
        return [tool_use("search_products", _search_args(text))]
    if cue and (wish.colours or wish.max_price or wish.who or wish.fabrics or wish.cheapest):
        return [tool_use("search_products", _search_args(text))]
    if (cue or _has(text, *STRONG_CUE)) and _has(text, *GENERIC):
        # "Suggest me some clothes": start with what customers love, then narrow down.
        return [tool_use("search_products", {**_search_args("best sellers")})]
    # "What if I buy for 3,500?" carries on from a policy answer; it isn't a new request.
    if _has(text, *STRONG_CUE) and not _has(text, "what if", "if i", "agar", "اگر"):
        return say("ask_occasion")
    return None


# A request for products in general, with nothing to narrow it down.
GENERIC = (
    "what do you sell", "what products", "your products", "new arrivals", "collection",
    "options", "articles", "article", "items", "clothes", "products", "something",
    "anything", "stuff", "kapre", "kapray", "kapde", "kapray", "cheezein", "cheezen",
    "kuch", "کپڑے", "چیزیں", "کچھ", "suggest me", "suggest some", "recommend me",
    "recommend some", "show me some", "for me",
)  # fmt: skip
# "I am 6 feet", "5 ft 2", "main lamba hoon": height, which doesn't pick a size.
_HEIGHT = re.compile(
    r"\b\d\s*(?:feet|foot|ft|')|\b(?:tall|height|lamba|lambi|qad)\b|فٹ|قد", re.IGNORECASE
)


def wants_to_shop(text: str) -> bool:
    """A plain request to shop or use the bag, whatever the chat was about before."""
    return _has(text, *STRONG_CUE, *ADD, *VIEW_BAG, "show me", "dikhao", "دکھائیں")


def _search_args(query: str) -> dict[str, Any]:
    wish = parse_wish(query)
    return {"query": query, "max_price": wish.max_price or 0, "size": wish.size or "", "skip": 0,
            "exclude_ids": []}  # fmt: skip


# --- replying ---------------------------------------------------------------------------

OCCASION_NAMES: dict[Lang, dict[str, str]] = {
    "en": {"wedding": "a wedding", "mehndi": "a mehndi", "nikkah": "a nikkah", "eid": "Eid",
           "party": "a party", "office": "work", "casual": "every day", "winter": "winter",
           "summer": "summer", "gift": "a gift", "jummah": "Jummah",
           "cultural": "a traditional look"},
    "ur": {"wedding": "شادی", "mehndi": "مہندی", "nikkah": "نکاح", "eid": "عید",
           "party": "پارٹی", "office": "دفتر", "casual": "روزانہ", "winter": "سردیوں",
           "summer": "گرمیوں", "gift": "تحفے", "jummah": "جمعہ", "cultural": "روایتی انداز"},
    "roman_ur": {"wedding": "shaadi", "mehndi": "mehndi", "nikkah": "nikkah", "eid": "Eid",
                 "party": "party", "office": "office", "casual": "rozana", "winter": "sardiyon",
                 "summer": "garmiyon", "gift": "tohfe", "jummah": "Jummah",
                 "cultural": "riwayati look"},
}  # fmt: skip

S: dict[str, dict[Lang, str]] = {
    "found": {
        "en": "Here are {n} picks{why}.",
        "ur": "یہ رہے {n} انتخاب{why}۔",
        "roman_ur": "Ye rahe {n} picks{why}.",
    },
    "found_one": {
        "en": "Here's one pick{why}.",
        "ur": "یہ رہا ایک انتخاب{why}۔",
        "roman_ur": "Ye raha ek pick{why}.",
    },
    "no_more": {
        "en": "That's everything I have for that. Want to try another colour, occasion or budget?",
        "ur": "اس کے لیے بس یہی تھا۔ کوئی اور رنگ، موقع یا بجٹ آزمائیں؟",
        "roman_ur": "Is ke liye bas yehi tha. Koi aur rang, mauqa ya budget try karein?",
    },
    "one": {
        "en": "The {name} is Rs {price:,}{was}. {stock} Customers rate it {rating}/5.",
        "ur": "{name} کی قیمت Rs {price:,} ہے{was}۔ {stock} گاہکوں کی ریٹنگ {rating}/5 ہے۔",
        "roman_ur": "{name} Rs {price:,} ka hai{was}. {stock} Customers ki rating {rating}/5 hai.",
    },
    "was": {
        "en": " (on sale, was Rs {was:,})",
        "ur": " (سیل میں، پہلے Rs {was:,})",
        "roman_ur": " (sale mein, pehle Rs {was:,})",
    },
    "in_stock": {
        "en": "In stock in {sizes}.",
        "ur": "دستیاب سائز: {sizes}۔",
        "roman_ur": "Available sizes: {sizes}.",
    },
    "one_size": {
        "en": "It's one size and in stock.",
        "ur": "یہ ایک سائز میں ہے اور دستیاب ہے۔",
        "roman_ur": "Ye one size hai aur available hai.",
    },
    "sold_out_now": {
        "en": "It's sold out right now.",
        "ur": "یہ ابھی ختم ہے۔",
        "roman_ur": "Ye abhi khatam hai.",
    },
    "popular": {
        "en": "These are our best sellers, with what customers rate them out of 5.",
        "ur": "یہ ہماری سب سے زیادہ بکنے والی چیزیں ہیں، ساتھ میں گاہکوں کی ریٹنگ (5 میں سے)۔",
        "roman_ur": "Ye hamari best sellers hain, saath mein customers ki rating (5 mein se).",
    },
    "narrow_down": {
        "en": "Tell me the occasion, who it's for and your budget, and I'll narrow these down.",
        "ur": "موقع، کس کے لیے اور بجٹ بتائیں، میں انتخاب اور بہتر کر دوں گا۔",
        "roman_ur": "Mauqa, kis ke liye aur budget bataiye, main picks aur behtar kar doon ga.",
    },
    "height": {
        "en": "About size: ours go by chest, not height (S 36, M 38, L 40, XL 42 inches). "
        "Tell me your chest size and I'll show pieces in it.",
        "ur": "سائز کے بارے میں: ہمارے سائز قد سے نہیں، سینے کے ناپ سے ہیں (S 36، M 38، L 40، XL 42 انچ)۔ "
        "اپنا سینے کا ناپ بتائیں، میں اسی سائز کی چیزیں دکھاؤں گا۔",
        "roman_ur": "Size ke baare mein: hamare size qad se nahi, chest se hain (S 36, M 38, "
        "L 40, XL 42 inch). Apna chest size bataiye, main usi size ki cheezein dikhaoon ga.",
    },
    "no_budget": {
        "en": "Nothing fits under Rs {budget:,}, so here are the closest, lowest price first.",
        "ur": "Rs {budget:,} کے اندر کچھ نہیں ملا، اس لیے یہ سب سے قریب والے ہیں، کم قیمت پہلے۔",
        "roman_ur": "Rs {budget:,} ke andar kuch nahi mila, is liye ye sab se qareeb wale hain, "
        "kam qeemat pehle.",
    },
    "missed_colour": {
        "en": "I couldn't find that colour, so here are the nearest options.",
        "ur": "یہ رنگ نہیں ملا، اس لیے یہ قریب ترین انتخاب ہیں۔",
        "roman_ur": "Ye rang nahi mila, is liye ye qareeb tareen options hain.",
    },
    "missed_occasion": {
        "en": "Nothing is made just for that, but these come close.",
        "ur": "خاص اس کے لیے کچھ نہیں، لیکن یہ قریب ہیں۔",
        "roman_ur": "Khaas is ke liye kuch nahi, lekin ye qareeb hain.",
    },
    "none": {
        "en": "I couldn't find a match. Tell me the occasion, a colour or your budget and "
        "I'll look again.",
        "ur": "کوئی میچ نہیں ملا۔ موقع، رنگ یا بجٹ بتائیں، میں دوبارہ دیکھتا ہوں۔",
        "roman_ur": "Koi match nahi mila. Mauqa, rang ya budget batayein, main dobara dekhta hoon.",
    },
    "more": {
        "en": ' Say "show more" for more, or tap a size to add one to your bag.',
        "ur": ' مزید کے لیے "اور دکھائیں" لکھیں، یا سائز چن کر بیگ میں ڈالیں۔',
        "roman_ur": ' Aur dekhne ke liye "aur dikhao" likhein, ya size chun kar bag mein daalein.',
    },
    "tap": {
        "en": " Tap a size to add one to your bag.",
        "ur": " سائز چن کر بیگ میں ڈالیں۔",
        "roman_ur": " Size chun kar bag mein daalein.",
    },
    "tip": {
        "en": " Styling tip: {tip}",
        "ur": " اسٹائلنگ مشورہ: {tip}",
        "roman_ur": " Styling tip: {tip}",
    },
    "one_size_note": {
        "en": " It's one size, so there's no size to pick.",
        "ur": " یہ ایک ہی سائز میں آتا ہے، اس لیے سائز چننے کی ضرورت نہیں۔",
        "roman_ur": " Ye ek hi size mein aata hai, is liye size chunne ki zaroorat nahi.",
    },
    "added": {
        "en": "Added {name}{size} to your bag. Your total is Rs {total:,}{delivery}.",
        "ur": "{name}{size} آپ کے بیگ میں ڈال دیا۔ کل رقم Rs {total:,}{delivery}۔",
        "roman_ur": "{name}{size} aap ke bag mein daal diya. Total Rs {total:,}{delivery}.",
    },
    "free_delivery": {
        "en": ", with free delivery",
        "ur": "، ڈیلیوری مفت",
        "roman_ur": ", delivery free",
    },
    "gap": {
        "en": " (Rs {total_with:,} with delivery). Add Rs {gap:,} more for free delivery",
        "ur": " (ڈیلیوری کے ساتھ Rs {total_with:,})۔ مفت ڈیلیوری کے لیے Rs {gap:,} کی مزید "
        "خریداری کریں",
        "roman_ur": " (delivery ke saath Rs {total_with:,}). Free delivery ke liye Rs {gap:,} "
        "ki aur shopping karein",
    },
    "bag": {
        "en": "Your bag has {count}: {lines}. Total Rs {total:,}{delivery}.",
        "ur": "آپ کے بیگ میں {count}: {lines}۔ کل Rs {total:,}{delivery}۔",
        "roman_ur": "Aap ke bag mein {count} hain: {lines}. Total Rs {total:,}{delivery}.",
    },
    "bag_empty": {
        "en": "Your bag is empty. Tell me what you're shopping for and I'll find something.",
        "ur": "آپ کا بیگ خالی ہے۔ بتائیں آپ کیا ڈھونڈ رہے ہیں، میں کچھ تلاش کرتا ہوں۔",
        "roman_ur": "Aap ka bag khali hai. Batayein aap kya dhoond rahe hain, main kuch "
        "talaash karta hoon.",
    },
    "removed": {
        "en": "Removed {name}. ",
        "ur": "{name} نکال دیا۔ ",
        "roman_ur": "{name} nikal diya. ",
    },
    "not_in_bag": {
        "en": "That isn't in your bag.",
        "ur": "یہ آپ کے بیگ میں نہیں ہے۔",
        "roman_ur": "Ye aap ke bag mein nahi hai.",
    },
    "size_needed": {
        "en": "Which size would you like for the {name}? In stock: {sizes}.",
        "ur": "{name} کے لیے کون سا سائز چاہیے؟ دستیاب: {sizes}۔",
        "roman_ur": "{name} ke liye kaunsa size chahiye? Available: {sizes}.",
    },
    "size_out": {
        "en": "The {name} is out of stock in {size}. In stock: {sizes}. Which would you like?",
        "ur": "{name} سائز {size} میں ختم ہے۔ دستیاب: {sizes}۔ کون سا چاہیے؟",
        "roman_ur": "{name} size {size} mein khatam hai. Available: {sizes}. Kaunsa chahiye?",
    },
    "sold_out": {
        "en": "Sorry, the {name} is sold out. Want me to find something similar?",
        "ur": "معذرت، {name} ختم ہو چکا ہے۔ کیا میں ملتی جلتی چیز ڈھونڈوں؟",
        "roman_ur": "Maazrat, {name} khatam ho chuka hai. Kya main milti julti cheez dhoondun?",
    },
    "which_one": {
        "en": 'Which one would you like? Tell me its name, or say "the first one", "the '
        'second one" and so on.',
        "ur": 'آپ کون سا لینا چاہیں گے؟ اس کا نام بتائیں، یا "پہلا"، "دوسرا" وغیرہ لکھیں۔',
        "roman_ur": 'Aap kaunsa lena chahenge? Uska naam batayein, ya "pehla", "doosra" '
        "waghera likhein.",
    },
    "ask_occasion": {
        "en": "Happy to help! What's the occasion, who is it for, and do you have a budget?",
        "ur": "ضرور! موقع کیا ہے، کس کے لیے ہے، اور آپ کا بجٹ کتنا ہے؟",
        "roman_ur": "Zaroor! Mauqa kya hai, kis ke liye hai, aur aap ka budget kitna hai?",
    },
    "not_sold": {
        "en": "We only make kurtas, dupattas, shawls, waistcoats, trousers and festive sets, "
        "so I can't help with that one. Want me to suggest something from these?",
        "ur": "ہم صرف کرتے، دوپٹے، شالیں، واسکٹ، شلوار/ٹراؤزر اور تہوار کے سیٹ بناتے ہیں، اس لیے "
        "اس میں مدد نہیں کر سکتا۔ کیا ان میں سے کچھ بتاؤں؟",
        "roman_ur": "Hum sirf kurtay, dupattay, shawls, waistcoats, trousers aur festive sets "
        "banate hain, is liye is mein madad nahi kar sakta. Kya in mein se kuch suggest karoon?",
    },
    "compare": {
        "en": "{a} is Rs {pa:,} in {fa}, good for {oa}. {b} is Rs {pb:,} in {fb}, good for "
        "{ob}. {cheaper} costs Rs {diff:,} less{rated}.",
        "ur": "{a} کی قیمت Rs {pa:,} ہے ({fa})، {oa} کے لیے اچھا۔ {b} کی قیمت Rs {pb:,} ہے "
        "({fb})، {ob} کے لیے اچھا۔ {cheaper} Rs {diff:,} سستا ہے{rated}۔",
        "roman_ur": "{a} Rs {pa:,} ka hai ({fa}), {oa} ke liye acha. {b} Rs {pb:,} ka hai "
        "({fb}), {ob} ke liye acha. {cheaper} Rs {diff:,} sasta hai{rated}.",
    },
    "rated": {
        "en": ", and {best} is rated higher by customers ({r}/5)",
        "ur": "، اور {best} کی ریٹنگ زیادہ ہے ({r}/5)",
        "roman_ur": ", aur {best} ki rating zyada hai ({r}/5)",
    },
}

TIPS: dict[str, dict[Lang, str]] = {
    "kurta": {
        "en": "pair it with our white cotton trousers (Rs 1,590) for a clean, classic look.",
        "ur": "اسے ہمارے سفید کاٹن ٹراؤزر (Rs 1,590) کے ساتھ پہنیں، صاف ستھرا کلاسک انداز۔",
        "roman_ur": "isay hamare white cotton trousers (Rs 1,590) ke saath pehnein, classic "
        "look ke liye.",
    },
    "festive": {
        "en": "a phulkari or gold organza dupatta lifts a plain kurta for an evening event.",
        "ur": "پھلکاری یا سنہری آرگنزا دوپٹہ سادہ کرتے کو تقریب کے لیے نکھار دیتا ہے۔",
        "roman_ur": "phulkari ya golden organza dupatta saade kurtay ko function ke liye "
        "nikhaar deta hai.",
    },
    "shawl": {
        "en": "a shawl looks best over a plain kurta, so let the border be the statement.",
        "ur": "شال سادہ کرتے کے اوپر سب سے اچھی لگتی ہے، اس کا بارڈر ہی کافی ہے۔",
        "roman_ur": "shawl saade kurtay ke upar sab se achi lagti hai, uska border hi kaafi hai.",
    },
    "men": {
        "en": "add the black waistcoat (Rs 4,990) over a kurta for weddings.",
        "ur": "شادیوں کے لیے کرتے پر کالی واسکٹ (Rs 4,990) پہنیں۔",
        "roman_ur": "shaadiyon ke liye kurtay par black waistcoat (Rs 4,990) pehnein.",
    },
}


def _tip(results: list[dict[str, Any]], understood: dict[str, Any], lang: Lang) -> str:
    first = catalog.by_id(results[0]["id"]) if results else None
    if first is None:
        return ""
    festive = set(understood.get("occasions", [])) & {"wedding", "mehndi", "nikkah", "party"}
    if first.for_ == "men" and festive and first.category == "kurta":
        key = "men"
    elif first.category == "kurta" and festive and first.for_ == "women":
        key = "festive"
    elif first.category == "kurta":
        key = "kurta"
    elif first.category == "shawl":
        key = "shawl"
    else:
        return ""
    return S["tip"][lang].format(tip=TIPS[key][lang])


def _why(understood: dict[str, Any], lang: Lang) -> str:
    parts = []
    names = OCCASION_NAMES[lang]
    occasions = [names[o] for o in understood.get("occasions", []) if o in names]
    if lang == "en":
        if occasions:
            parts.append("for " + " and ".join(occasions))
        if understood.get("who") in ("men", "women"):
            parts.append("for " + understood["who"])
        if understood.get("max_price"):
            parts.append(f"under Rs {understood['max_price']:,}")
        if understood.get("size"):
            parts.append(f"in size {understood['size']}")
        if understood.get("sale"):
            parts.append("on sale")
        return (" " + " ".join(parts)) if parts else ""
    if lang == "roman_ur":
        if occasions:
            parts.append(" aur ".join(occasions) + " ke liye")
        if understood.get("max_price"):
            parts.append(f"Rs {understood['max_price']:,} tak")
        if understood.get("size"):
            parts.append(f"size {understood['size']} mein")
        return (" " + ", ".join(parts)) if parts else ""
    if occasions:
        parts.append(" اور ".join(occasions) + " کے لیے")
    if understood.get("max_price"):
        parts.append(f"Rs {understood['max_price']:,} تک")
    return (" " + "، ".join(parts)) if parts else ""


def _one(card: dict[str, Any], lang: Lang) -> str:
    """Everything about one product the customer named: price, stock, rating."""
    sizes = [s["size"] for s in card["sizes"] if s["in_stock"]]
    if not sizes:
        stock = S["sold_out_now"][lang]
    elif len(card["sizes"]) == 1 and sizes[0] not in catalog.SIZES:
        stock = S["one_size"][lang]
    else:
        stock = S["in_stock"][lang].format(sizes=", ".join(sizes))
    was = S["was"][lang].format(was=card["was"]) if card.get("was") else ""
    return (
        S["one"][lang].format(
            name=card["name"], price=card["price"], was=was, stock=stock, rating=card["rating"]
        )
        + S["tap"][lang]
    )


def _delivery(bag: dict[str, Any], lang: Lang) -> str:
    if bag.get("delivery", 0) == 0:
        return S["free_delivery"][lang]
    return S["gap"][lang].format(total_with=bag["total"], gap=bag["free_delivery_gap"])


def _items(n: int, lang: Lang) -> str:
    if lang == "ur":
        return f"{n} چیز" if n == 1 else f"{n} چیزیں"
    return f"{n} item" if n == 1 else f"{n} items"


def after_tool(
    name: str, data: dict[str, Any], err: bool, lang: Lang, text: str = ""
) -> str | None:
    """The words that go with a stylist tool's result, or None for other tools.

    ``text`` is the customer's message, for notes that depend on how they asked.
    """
    words = _after_tool(name, data, err, lang, text)
    if words is None or name != "search_products" or err or not data.get("results"):
        return words
    understood = data.get("understood") or {}
    if understood.get("popular") and not parse_wish(text).popular:
        # A general "suggest me something": the best sellers, then what would narrow them.
        words = S["popular"][lang] + " " + S["narrow_down"][lang]
    if _HEIGHT.search(text):
        words += " " + S["height"][lang]
    return words


def _after_tool(
    name: str, data: dict[str, Any], err: bool, lang: Lang, text: str = ""
) -> str | None:
    if name == "search_products":
        results = data.get("results") or []
        if not results:
            return S["no_more"][lang] if data.get("skipped") else S["none"][lang]
        understood = data.get("understood") or {}
        if len(results) == 1 and (understood.get("products") or not understood.get("occasions")):
            return _one(results[0], lang)
        if data.get("note") == "nothing_in_budget":
            head = S["no_budget"][lang].format(budget=understood.get("max_price", 0))
        elif "colour" in (data.get("missed") or []):
            head = S["missed_colour"][lang]
        elif "occasion" in (data.get("missed") or []):
            head = S["missed_occasion"][lang]
        elif understood.get("popular"):
            head = S["popular"][lang]
        else:
            key = "found_one" if len(results) == 1 else "found"
            head = S[key][lang].format(n=len(results), why=_why(understood, lang))
        tail = S["more"][lang] if data.get("more") else S["tap"][lang]
        return head + _tip(results, understood, lang) + tail
    if name == "add_to_bag":
        if err:
            code = data.get("error")
            sizes = ", ".join(data.get("sizes_in_stock") or []) or "-"
            pname = data.get("product", "")
            if code == "size_needed":
                return S["size_needed"][lang].format(name=pname, sizes=sizes)
            if code == "size_out_of_stock":
                return S["size_out"][lang].format(name=pname, size=data.get("size"), sizes=sizes)
            if code == "sold_out":
                return S["sold_out"][lang].format(name=pname)
            return S["which_one"][lang]
        added = data.get("added") or {}
        if added.get("size") == "One size" and _size_in(text):
            note = S["one_size_note"][lang]
        else:
            note = ""
        bag = data.get("bag") or {}
        size = added.get("size", "")
        size_text = f" ({size})" if size and size in catalog.SIZES else ""
        return (
            S["added"][lang].format(
                name=added.get("name", ""),
                size=size_text,
                total=bag.get("subtotal", 0),
                delivery=_delivery(bag, lang),
            )
            + note
        )
    if name in ("view_bag", "remove_from_bag"):
        if err:
            return S["not_in_bag"][lang]
        bag = data.get("bag") or {}
        head = S["removed"][lang].format(name=data["removed"]) if data.get("removed") else ""
        if not bag.get("items"):
            return head + S["bag_empty"][lang]
        lines = ", ".join(
            f"{i['name']}" + (f" ({i['size']})" if i["size"] in catalog.SIZES else "")
            + (f" x{i['qty']}" if i["qty"] > 1 else "")
            for i in bag["items"]
        )  # fmt: skip
        return head + S["bag"][lang].format(
            count=_items(bag["count"], lang),
            lines=lines,
            total=bag["subtotal"],
            delivery=_delivery(bag, lang),
        )
    return None


def compare(history: History, lang: Lang) -> str:
    shown = [p for pid in _shown(history)[:2] if (p := catalog.by_id(pid))]
    a, b = shown[0], shown[1]
    names = OCCASION_NAMES[lang]
    cheaper, dearer = (a, b) if a.price <= b.price else (b, a)
    best = a if a.rating >= b.rating else b
    rated = S["rated"][lang].format(best=best.name, r=best.rating) if a.rating != b.rating else ""
    return S["compare"][lang].format(
        a=a.name, pa=a.price, fa=a.fabric, oa=names.get(a.occasions[0], a.occasions[0]),
        b=b.name, pb=b.price, fb=b.fabric, ob=names.get(b.occasions[0], b.occasions[0]),
        cheaper=cheaper.name, diff=dearer.price - cheaper.price, rated=rated,
    )  # fmt: skip
