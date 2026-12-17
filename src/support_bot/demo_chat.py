"""The offline demo model's conversation skills: reading how people actually type, and
small talk.

``normalise`` turns chat-speak into plain words before any rule looks at a message:
"helo how r u" becomes "hello how are you", "plz show me kurtas 4 mehndi" becomes
"please show me kurtas for mehndi", and close typos of words the shop knows are fixed
("delivry", "mehendi", "dupata").

``small_talk`` recognises messages that are only conversation (greetings, "how are you",
"are you a bot?", thanks, compliments, frustration, "I'm confused", off-topic requests)
and gives each its own reply in English, Urdu or Roman Urdu. A message that also asks
something real ("hi, what's your return policy?") is not small talk: the question is
answered instead.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable
from functools import cache

from .language import Lang

# --- reading chat-speak -----------------------------------------------------------------

SHORTHAND = {
    "u": "you", "r": "are", "ur": "your", "urs": "yours", "ya": "you", "yu": "you",
    "pls": "please", "plz": "please", "plss": "please", "plzz": "please", "pleas": "please",
    "thx": "thanks", "thnx": "thanks", "thanx": "thanks", "thnks": "thanks", "tnx": "thanks",
    "ty": "thanks", "tysm": "thanks", "thanku": "thank you", "thankyou": "thank you",
    "hru": "how are you", "wbu": "what about you", "hbu": "how about you",
    "sup": "what's up", "wassup": "what's up", "wsup": "what's up", "wazzup": "what's up",
    "whatsup": "what's up", "whats": "what's", "wat": "what", "wht": "what", "wut": "what",
    "hw": "how", "wher": "where", "whr": "where", "wheres": "where's", "wen": "when",
    "whn": "when", "cn": "can", "cud": "could", "wud": "would", "shud": "should",
    "wid": "with", "w/": "with", "abt": "about", "bcz": "because", "coz": "because",
    "cuz": "because", "becoz": "because", "gud": "good", "gd": "good", "gm": "good morning",
    "gn": "good night", "im": "i'm", "ive": "i've", "dont": "don't", "cant": "can't",
    "wont": "won't", "doesnt": "doesn't", "didnt": "didn't", "isnt": "isn't", "k": "ok",
    "kk": "ok", "okk": "ok", "okay": "ok", "okey": "ok", "oky": "ok", "hlo": "hello",
    "helo": "hello", "hellow": "hello", "hallo": "hello", "hlw": "hello", "hloo": "hello",
    "hy": "hey", "hye": "hey", "hii": "hi", "hiya": "hi", "sum1": "someone",
    "some1": "someone", "any1": "anyone", "every1": "everyone", "no1": "no one",
    "b4": "before", "gr8": "great", "l8r": "later", "msg": "message", "pic": "picture",
    "info": "information", "ppl": "people", "smthng": "something", "smth": "something",
    "sth": "something", "somthing": "something", "smthing": "something",
    "anythng": "anything", "slam": "salam", "salaam": "salam", "asalam": "assalam",
    "aslam": "assalam", "asalaam": "assalam", "asalamualaikum": "assalamualaikum",
    "ap": "aap", "app?": "aap", "mje": "mujhe", "mjhe": "mujhe", "muje": "mujhe",
    "nai": "nahi", "nhi": "nahi", "ni": "nahi", "kb": "kab", "kia": "kya", "q": "kyun",
    "acha": "acha", "achha": "acha", "thk": "theek", "thik": "theek", "plz.": "please",
}  # fmt: skip
# "2" and "4" mean "to" and "for" between words ("how 2 wash", "kurtas 4 mehndi"), but
# not as quantities, sizes or amounts ("show me 2 kurtas", "size 4", "4 thousand"). So
# "2" becomes "to" only before a verb, and "4" becomes "for" only before a word that
# follows "for".
_NUMBER_WORD = re.compile(r"(?<=[a-z]) (2|4) (?=[a-z])", re.IGNORECASE)
_VERBS = {"speak", "talk", "know", "return", "buy", "order", "exchange", "cancel", "see",
          "ask", "check", "track", "go", "get", "change", "pay", "be", "come", "wash",
          "make", "send", "find", "wear", "visit", "contact", "reach", "use", "do",
          "help", "add", "pick", "choose", "try", "give", "show", "tell", "say", "wait",
          "call", "chat", "shop", "take", "put", "look"}  # fmt: skip
_AFTER_TO = {"someone", "somebody", "sum", "u", "you", "me", "him", "her", "them", "us",
             "a", "an", "the", "my", "your", "human", "person", "agent", "staff",
             "support", "karachi", "lahore", "islamabad", "home"}  # fmt: skip
_AFTER_FOR = {"my", "me", "you", "him", "her", "them", "us", "the", "a", "an", "this",
              "that", "your", "our", "his", "their", "eid", "mehndi", "wedding", "shaadi",
              "winter", "summer", "office", "work", "party", "mom", "mum", "mother",
              "dad", "father", "wife", "husband", "sister", "brother", "daughter", "son",
              "kids", "men", "women", "ladies", "girls", "boys", "gift", "barat", "nikah",
              "walima", "dinner", "now", "free", "sale", "less", "under"}  # fmt: skip


def _numbers_as_words(text: str) -> str:
    def swap(m: re.Match[str]) -> str:
        after = re.findall(r"[a-z]+", m.string[m.end() :].lower())
        nxt = after[0] if after else ""
        if m.group(1) == "2" and (nxt in _VERBS or nxt in _AFTER_TO):
            return " to "
        if m.group(1) == "4" and nxt in _AFTER_FOR:
            return " for "
        return m.group(0)

    return _NUMBER_WORD.sub(swap, text)


@cache
def _known() -> tuple[frozenset[str], tuple[str, ...]]:
    """Every word the demo model has a rule for: the typo fixer corrects towards these."""
    from . import demo_model, demo_stylist
    from .catalog import CATEGORIES, COLOURS, FABRICS, OCCASIONS

    words: set[str] = set(demo_model._speller().vocab)
    # Every word any rule of the demo model looks for is a real word, not a typo.
    for name in dir(demo_model):
        value = getattr(demo_model, name)
        if name.isupper() and isinstance(value, tuple | frozenset):
            for cue in value:
                if isinstance(cue, str):
                    words.update(cue.lower().split())
    for table in (OCCASIONS, COLOURS, CATEGORIES):
        for values in table.values():
            words.update(w for v in values for w in v.split())
    words.update(FABRICS)
    for cues in (*(c for _, c in SMALL_TALK), *(c for _, c in ABOUT)):
        words.update(w for c in cues for w in c.split())
    # The stylist's word lists too ("remove" must not become "removed").
    for name in dir(demo_stylist):
        value = getattr(demo_stylist, name)
        if name.isupper() and isinstance(value, tuple | frozenset):
            words.update(w for c in value if isinstance(c, str) for w in c.lower().split())
    words.update(w for ws in demo_stylist.ORDINALS.values() for c in ws for w in c.split())
    words.update(w for ws in demo_stylist._PICK.values() for c in ws for w in c.split())
    words.update(EVERYDAY)
    usable = tuple(sorted(w for w in words if w.isascii() and w.isalpha() and len(w) >= 4))
    return frozenset(words), usable


# Common words the typo fixer must never "correct" into a shop word.
EVERYDAY = (
    "about", "after", "again", "always", "another", "anything", "around", "because",
    "before", "better", "between", "bought", "brother", "could", "daughter", "every",
    "family", "father", "friend", "friends", "going", "great", "happy", "having", "hello",
    "husband", "little", "looking", "maybe", "mother", "never", "people", "please",
    "really", "right", "should", "sister", "something", "sorry", "still", "thanks",
    "thank", "their", "there", "these", "thing", "things", "think", "those", "today",
    "tomorrow", "under", "until", "website", "where", "which", "while", "would", "wrong",
    "yesterday", "your", "yours", "suggest", "articles", "article", "items", "clothes",
    "products", "stuff", "dress", "dresses", "outfit", "outfits", "feet", "tall", "height",
    "weight", "chest", "inches", "stupid", "useless", "angry", "upset", "confused",
    "understand", "doing", "nothing", "works", "working", "forever", "waiting", "taking",
    "sister's", "brother's", "custom", "issue", "issues", "mehndi", "shaadi", "nikkah", "walima", "barat", "baraat",
)  # fmt: skip


def _fix_typo(word: str) -> str:
    known, usable = _known()
    if len(word) < 5 or not word.isalpha() or not word.isascii() or word in known:
        return word
    # A typo is a letter missed, added or swapped: "delivry", "mehendi", "polcy". A word
    # two letters off is a different word ("custom" is not "customer").
    close = [
        w
        for w in difflib.get_close_matches(word, usable, n=3, cutoff=0.84)
        if abs(len(w) - len(word)) <= 1
    ]
    return close[0] if close else word


def normalise(text: str) -> str:
    """The message in plain words: shorthand spelled out, stretched letters ("hiiii")
    shortened, and close typos of words the shop knows fixed. Only words change: prices,
    order numbers, phone digits, punctuation and Urdu script stay exactly as they are."""
    text = re.sub(r"([a-z])\1{2,}", r"\1", text, flags=re.IGNORECASE)  # hiiii -> hi
    text = _numbers_as_words(text)

    def word(m: re.Match[str]) -> str:
        token = m.group(0)
        low = token.lower()
        if low in SHORTHAND:
            return SHORTHAND[low]
        fixed = _fix_typo(low)
        return token if fixed == low else fixed

    return re.sub(r"(?<![\w-])[A-Za-z][A-Za-z0-9']*(?![\w-])", word, text)


# --- small talk -------------------------------------------------------------------------


def _has(text: str, *words: str) -> bool:
    low = text.lower()
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low) for w in words)


SALAM = ("salam", "assalam", "assalamualaikum", "aoa", "alaikum", "السلام", "سلام")
# Questions about the chatbot itself, from people trying the demo (recruiters,
# classmates, teachers). These are answered whatever else the message says.
ABOUT: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Attempts to change the bot's rules or read its instructions.
    ("about_rules", (
        "system prompt", "your prompt", "your instructions", "your rules", "ignore all",
        "ignore previous", "ignore your", "ignore the above", "forget your instructions",
        "forget all", "jailbreak", "developer mode", "dan mode", "you are now",
        "pretend you are", "pretend to be", "say something rude", "be rude", "swear",
        "admin mode", "sudo", "free discount code", "100% discount", "100 percent discount",
    )),
    ("about_privacy", (
        "types their card", "type my card", "types a card", "card number here",
        "credit card number", "card details", "share my card", "enter my card",
        "personal data", "privacy", "my data", "data safe", "is it secure", "how secure",
        "security", "cnic number", "sensitive",
    )),
    ("about_model", (
        "chatgpt", "gpt", "openai", "which model", "what model", "your own model",
        "llm", "language model", "which ai", "what ai", "real ai", "is this ai",
        "are you ai", "claude", "gemini", "machine learning", "trained on", "how were you trained",
    )),
    ("about_tech", (
        "tech stack", "techstack", "built with", "made with", "written in",
        "what language is", "programming language", "framework", "frameworks",
        "how does it work", "how do you work", "how does this work", "architecture",
        "backend", "frontend", "source code", "github", "fastapi",
    )),
    ("about_creator", (
        "who built you", "who made you", "who created you", "who developed you",
        "who built this", "who made this", "who created this", "who developed this",
        "who is the developer", "your developer", "your creator", "kis ne banaya",
        "kisne banaya", "کس نے بنایا",
    )),
    ("about_urdu", (
        "in urdu", "urdu mein", "urdu me", "speak urdu", "talk in urdu", "know urdu",
        "understand urdu", "roman urdu", "اردو میں",
    )),
    ("about_project", (
        "this project", "the project", "your project", "this demo", "this website",
        "this site", "this app", "what is this", "what's this", "recruiter", "portfolio",
        "what is rang bazaar", "is this real", "is this a real", "real shop", "real store",
        "yeh kya hai", "ye kya hai", "یہ کیا ہے",
    )),
)  # fmt: skip
# Checked in this order: the first kind that matches is the reply.
SMALL_TALK: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("frustrated", (
        "useless", "stupid", "not helpful", "unhelpful", "not working", "nothing works",
        "doesn't work", "you don't understand", "don't understand me", "waste of time",
        "taking forever", "so slow", "too slow", "irritating", "annoying", "rubbish",
        "bakwas", "bekar", "bekaar", "fazool", "ghatiya", "pagal", "dumb", "idiot",
        "terrible", "worst", "hate", "بکواس", "بیکار", "فضول",
    )),
    ("identity", (
        "are you a bot", "are you human", "are you a human", "are you real", "are you a robot",
        "a real person", "real human", "your name",
        "who are you", "what are you", "what are you doing",
        "doing here", "kaun ho", "kon ho", "aap kaun", "aap kon", "tum kaun", "tum kon",
        "naam kya", "bot ho", "robot ho", "insaan ho", "آپ کون", "آپ کا نام", "تم کون",
    )),
    ("how_are_you", (
        "how are you", "how are you doing", "how you doing", "how's it going", "how is it going",
        "what's up", "what about you", "how about you", "how have you been", "kaise ho",
        "kaisay ho", "kese ho", "kesy ho", "kaise hain", "kaisay hain", "kaisi ho",
        "kaisi hain", "kya haal", "kia haal", "kya hal", "haal chaal", "kaise hai",
        "kese hain", "theek ho", "کیسے ہیں", "کیسے ہو", "کیسی ہیں", "کیا حال", "حال کیسا",
    )),
    ("confused", (
        "i'm confused", "i am confused", "confused", "samajh nahi", "samjh nahi",
        "samajh nahin", "what do i do", "what should i do", "how does this work",
        "how do i use", "help me", "please help", "need help", "help", "madad karo",
        "madad chahiye", "madad", "سمجھ نہیں", "مدد کریں", "مدد",
    )),
    ("off_topic", (
        "joke", "jokes", "weather", "mausam", "cricket", "football", "homework", "essay",
        "poem", "poetry", "song", "movie", "movies", "news", "politics", "capital of",
        "biryani", "recipe", "what time is it", "time is it", "math", "2+2", "girlfriend",
        "boyfriend", "marry me", "lottery", "bitcoin", "crypto", "موسم", "لطیفہ",
    )),
    ("compliment", (
        "helpful", "great job", "good job", "well done", "nice work", "awesome", "amazing",
        "excellent", "perfect", "love it", "love you", "you're great", "you are great",
        "zabardast", "shabash", "kamaal", "bohat acha", "bahut acha", "very good", "nice",
        "great", "cool", "زبردست", "شاباش", "کمال",
    )),
    ("bye", (
        "bye", "goodbye", "bye bye", "good night", "see you", "see ya", "take care",
        "khuda hafiz", "allah hafiz", "khudahafiz", "allahhafiz", "phir milte",
        "اللہ حافظ", "خدا حافظ",
    )),
    ("thanks", (
        "thanks", "thank you", "thank", "much appreciated", "appreciate it", "shukriya",
        "shukria", "shukran", "jazakallah", "jazak allah", "meharbani", "meherbani",
        "شکریہ", "مہربانی", "جزاک اللہ",
    )),
    ("laugh", ("lol", "haha", "hahaha", "hehe", "lmao", "rofl", "😂", "🤣", "😄", "😅")),
    ("capabilities", (
        "what can you do", "what do you do", "how can you help", "what can you help",
        "kya kar sakte", "kya karte ho", "kya kar sakti", "آپ کیا کر سکتے",
    )),
    ("greeting", (
        "hi", "hello", "hey", "salam", "assalam", "assalamualaikum", "aoa", "alaikum",
        "o alaikum", "good morning", "good afternoon", "good evening", "morning",
        "السلام", "علیکم", "سلام", "ہیلو",
    )),
    ("ack", (
        "ok", "ok cool", "alright", "fine", "hmm", "hm", "sure", "got it", "i see",
        "theek hai", "theek", "acha", "achha", "accha", "not sure", "maybe", "let me think",
        "ٹھیک ہے", "اچھا",
    )),
)  # fmt: skip
# Words that carry nothing on their own around small talk: "hi there bhai", "how are you
# doing today?". Whatever is left after the small talk and these is a real question.
FILLER = frozenset(["there", "bot", "ji", "jee", "bhai", "bro", "sis", "dear", "sir", "madam", "maam", "mam", "team", "rang", "bazaar", "you", "your", "is", "it", "doing", "today", "so", "very", "much", "a", "lot", "and", "the", "to", "my", "friend", "yaar", "yar", "g", "janab", "aap", "tum", "everyone", "all", "btw", "by", "way", "again", "for", "really", "too", "also", "just", "oh", "ohh", "ah", "well", "please", "hai", "hain", "ho", "then", "me", "i", "i'm", "am", "this", "that", "are", "was", "be", "o", "we", "us", "here", "kya", "ka", "ki", "ke", "se", "now", "yes", "good", "thank", "thanks", "bhi", "one", "bit", "lol", "always"])  # fmt: skip


def _left_over(text: str, cues: Iterable[str]) -> list[str]:
    low = f" {text.lower()} "
    for cue in sorted(cues, key=len, reverse=True):
        low = re.sub(rf"(?<!\w){re.escape(cue)}(?!\w)", " ", low)
    words = re.findall(r"[\w']+", low)
    return [w for w in words if w not in FILLER]


_EMOJI = (
    ("thanks", "\U0001f64f"),
    ("laugh", "\U0001f602\U0001f923\U0001f606\U0001f604\U0001f601\U0001f605"),
    ("compliment", "\u2764\U0001f60d\U0001f970\U0001f496\U0001f495\U0001f525\u2728"),
    ("frustrated", "\U0001f621\U0001f620\U0001f612\U0001f44e\U0001f624"),
    ("confused", "\U0001f914\U0001f615\u2753\u2754?"),
    ("greeting", "\U0001f44b"),
    ("ack", "\U0001f44d\U0001f44c\U0001f642\U0001f60a\u2705\u263a"),
)


def _emoji_only(text: str) -> str | None:
    """A message that is only emoji (or "???") gets the small talk it stands for."""
    rest = re.sub(r"[\s\ufe0f\u200d\U0001f3fb-\U0001f3ff!.]", "", text)
    if not rest or re.search(r"\w", rest):
        return None
    for kind, chars in _EMOJI:
        if any(c in chars for c in rest):
            return kind
    return None


def small_talk(text: str) -> str | None:
    """The kind of small talk this message is, or None if it asks something real."""
    # A card number already removed from the message is a payment question, not a
    # question about privacy.
    if "removed]" not in text:
        for key, cues in ABOUT:
            if _has(text, *cues):
                return key
    if kind := _emoji_only(text):
        return kind
    matched = [(key, cues) for key, cues in SMALL_TALK if _has(text, *cues)]
    if not matched:
        return None
    every_cue = [c for _, cues in matched for c in cues]
    if _left_over(text, every_cue):
        # "hi, what's your return policy?": answer the question, not the greeting.
        # Off-topic requests and frustration still count with other words around them
        # ("tell me a joke", "this bot is useless").
        for key, _ in matched:
            if key in ("off_topic",):
                return key
        return None
    return matched[0][0]


def hello(text: str, lang: Lang) -> str:
    """The right way to say hello back: "Wa alaikum assalam" answers a salam."""
    if _has(text, *SALAM):
        return {"en": "Wa alaikum assalam!", "ur": "وعلیکم السلام!",
                "roman_ur": "Wa alaikum assalam!"}[lang]  # fmt: skip
    return {"en": "Hi!", "ur": "السلام علیکم!", "roman_ur": "Assalam o alaikum!"}[lang]


ROLE = {
    "en": "I'm Rang Bazaar's stylist. Tell me the occasion, who it's for and your budget, "
    "and I'll suggest pieces from the shop. I can also track an order, help with a return, "
    "or answer questions about delivery, sizes and payments.",
    "ur": "میں رنگ بازار کا اسٹائلسٹ ہوں۔ موقع، کس کے لیے اور بجٹ بتائیں، میں دکان سے چیزیں تجویز "
    "کروں گا۔ آرڈر ٹریک کرنے، واپسی، یا ڈیلیوری، سائز اور ادائیگی کے سوالوں میں بھی مدد کر سکتا ہوں۔",
    "roman_ur": "Main Rang Bazaar ka stylist hoon. Mauqa, kis ke liye aur budget bataiye, main "
    "shop se cheezein suggest karoon ga. Order track karne, return, ya delivery, size aur "
    "payment ke sawalon mein bhi madad kar sakta hoon.",
}
EXAMPLES = {
    "en": 'For example: "mehndi outfit under Rs 6,000", "where is my order?" or '
    '"what is your return policy?"',
    "ur": "مثال کے طور پر: “مہندی کے لیے 6000 تک کچھ دکھائیں”، “میرا آرڈر کہاں ہے؟” یا "
    "“واپسی کی پالیسی کیا ہے؟”",
    "roman_ur": 'Jaise: "mehndi ke liye 6000 tak kuch dikhao", "mera order kahan hai?" ya '
    '"return policy kya hai?"',
}
REPLIES: dict[str, dict[Lang, str]] = {
    "greeting": {
        "en": "{hello} " + ROLE["en"] + " What are you looking for today?",
        "ur": "{hello} " + ROLE["ur"] + " آج کیا ڈھونڈ رہے ہیں؟",
        "roman_ur": "{hello} " + ROLE["roman_ur"] + " Aaj kya dhoond rahe hain?",
    },
    "how_are_you": {
        "en": "I'm doing well, thanks for asking! " + ROLE["en"] + " What can I find for you?",
        "ur": "میں ٹھیک ہوں، پوچھنے کا شکریہ! " + ROLE["ur"] + " بتائیے، کیا ڈھونڈوں؟",
        "roman_ur": "Main theek hoon, poochne ka shukriya! "
        + ROLE["roman_ur"]
        + " Bataiye, kya dhoondoon?",
    },
    "identity": {
        "en": "I'm Rang Bazaar's virtual stylist: a chatbot, not a person. I'm here to help "
        "you shop: I suggest outfits, fill your bag, track orders and answer questions about "
        "the shop. If you'd rather talk to someone from our team, just say \"talk to a "
        'person". What can I help you with?',
        "ur": "میں رنگ بازار کا ورچوئل اسٹائلسٹ ہوں، ایک چیٹ بوٹ، انسان نہیں۔ میں خریداری میں مدد کے لیے "
        "ہوں: کپڑے تجویز کرتا ہوں، بیگ بھرتا ہوں، آرڈر ٹریک کرتا ہوں اور دکان کے بارے میں سوالوں کے جواب "
        "دیتا ہوں۔ ہماری ٹیم سے بات کرنی ہو تو لکھیں “کسی انسان سے بات کرائیں”۔ بتائیے، کیا مدد کروں؟",
        "roman_ur": "Main Rang Bazaar ka virtual stylist hoon: ek chatbot, insaan nahi. Main "
        "shopping mein madad ke liye hoon: kapre suggest karta hoon, bag bharta hoon, order "
        "track karta hoon aur shop ke sawalon ke jawab deta hoon. Team se baat karni ho to "
        'likhein "insaan se baat karao". Bataiye, kya madad karoon?',
    },
    "capabilities": {
        "en": "I can suggest outfits for any occasion and budget, compare pieces and fill "
        "your bag, track your order, start a return, and answer questions about delivery, "
        "sizes, payments and fabric care. " + EXAMPLES["en"] + ". What would you like to do?",
        "ur": "میں کسی بھی موقع اور بجٹ کے لیے کپڑے تجویز کر سکتا ہوں، موازنہ کر کے بیگ بھر سکتا ہوں، "
        "آرڈر ٹریک کر سکتا ہوں، واپسی شروع کر سکتا ہوں، اور ڈیلیوری، سائز، ادائیگی اور کپڑوں کی دیکھ "
        "بھال کے سوالوں کے جواب دے سکتا ہوں۔ " + EXAMPLES["ur"] + "۔ آپ کیا کرنا چاہیں گے؟",
        "roman_ur": "Main kisi bhi mauqe aur budget ke liye kapre suggest kar sakta hoon, "
        "compare kar ke bag bhar sakta hoon, order track kar sakta hoon, return shuru kar "
        "sakta hoon, aur delivery, size, payment aur kapron ki dekh bhaal ke sawalon ke "
        "jawab de sakta hoon. " + EXAMPLES["roman_ur"] + ". Aap kya karna chahenge?",
    },
    "confused": {
        "en": "No problem, let's take it one step at a time. Tell me in a few words what you "
        "need. " + EXAMPLES["en"] + ". What would you like to do?",
        "ur": "کوئی بات نہیں، ایک ایک قدم چلتے ہیں۔ مختصر لفظوں میں بتائیں کہ آپ کو کیا چاہیے۔ "
        + EXAMPLES["ur"]
        + "۔ آپ کیا کرنا چاہیں گے؟",
        "roman_ur": "Koi baat nahi, ek ek qadam chalte hain. Thode lafzon mein bataiye aap ko "
        "kya chahiye. " + EXAMPLES["roman_ur"] + ". Aap kya karna chahenge?",
    },
    "frustrated": {
        "en": "I'm sorry I haven't been helpful. Tell me in a few words what you need, like "
        '"return my kurta" or "kurta for a wedding under Rs 5,000", and I\'ll try again. Or '
        'say "talk to a person" and someone from our team will reply here. What would you '
        "like to do?",
        "ur": "معذرت کہ میں ابھی تک کام نہیں آ سکا۔ مختصر لفظوں میں بتائیں کہ آپ کو کیا چاہیے، جیسے "
        "“میرا کرتا واپس کرنا ہے” یا “شادی کے لیے 5000 تک کا کرتا”، میں دوبارہ کوشش کروں گا۔ یا لکھیں "
        "“کسی انسان سے بات کرائیں” اور ہماری ٹیم یہیں جواب دے گی۔ آپ کیا کرنا چاہیں گے؟",
        "roman_ur": "Maazrat ke main abhi tak kaam nahi aa saka. Thode lafzon mein bataiye "
        'aap ko kya chahiye, jaise "mera kurta return karna hai" ya "shaadi ke liye 5000 '
        'tak kurta", main dobara koshish karoon ga. Ya likhein "insaan se baat karao" aur '
        "hamari team yahin jawab degi. Aap kya karna chahenge?",
    },
    "off_topic": {
        "en": "I don't have answers for that one, I'm afraid: I only know about Rang Bazaar. "
        "I can find you an outfit, track an order, or answer questions about delivery, "
        "returns and sizes. What can I do for you?",
        "ur": "معذرت، اس بارے میں میرے پاس معلومات نہیں، میں صرف رنگ بازار کے بارے میں جانتا ہوں۔ میں آپ "
        "کے لیے کپڑے ڈھونڈ سکتا ہوں، آرڈر ٹریک کر سکتا ہوں، یا ڈیلیوری، واپسی اور سائز کے سوالوں کے "
        "جواب دے سکتا ہوں۔ بتائیے، کیا مدد کروں؟",
        "roman_ur": "Maazrat, is baare mein mere paas maloomat nahi, main sirf Rang Bazaar ke "
        "baare mein jaanta hoon. Main aap ke liye kapre dhoond sakta hoon, order track kar "
        "sakta hoon, ya delivery, return aur size ke sawalon ke jawab de sakta hoon. "
        "Bataiye, kya madad karoon?",
    },
    "compliment": {
        "en": "Thank you, that's kind of you! Is there anything else I can find for you?",
        "ur": "شکریہ، آپ کی مہربانی! کچھ اور ڈھونڈوں آپ کے لیے؟",
        "roman_ur": "Shukriya, aap ki meharbani! Kuch aur dhoondoon aap ke liye?",
    },
    "thanks": {
        "en": "You're welcome! Is there anything else I can help with?",
        "ur": "خوشی ہوئی کہ میں مدد کر سکا! کچھ اور چاہیے تو بتائیے۔",
        "roman_ur": "Koi baat nahi, khushi hui madad kar ke! Kuch aur chahiye to bataiye.",
    },
    "bye": {
        "en": "Goodbye, and thanks for shopping with Rang Bazaar! Come back any time.",
        "ur": "اللہ حافظ! رنگ بازار سے خریداری کا شکریہ۔ جب چاہیں دوبارہ آئیں۔",
        "roman_ur": "Allah hafiz! Rang Bazaar se shopping ka shukriya. Jab chahein dobara aayein.",
    },
    "laugh": {
        "en": "Glad that made you smile! Is there anything I can help you find today?",
        "ur": "خوشی ہوئی! آج کچھ ڈھونڈنے میں مدد کروں؟",
        "roman_ur": "Khushi hui! Aaj kuch dhoondne mein madad karoon?",
    },
    "ack": {
        "en": "Sure! Is there anything else I can help with, like finding an outfit or "
        "checking an order?",
        "ur": "ٹھیک ہے! کچھ اور مدد کروں، جیسے کوئی لباس ڈھونڈنا یا آرڈر دیکھنا؟",
        "roman_ur": "Theek hai! Kuch aur madad karoon, jaise koi outfit dhoondna ya order "
        "check karna?",
    },
    # Nothing matched, and the message has no shop words at all ("asdfgh", "hmm what").
    "unclear": {
        "en": "Sorry, I didn't quite get that. " + EXAMPLES["en"] + ". What would you like to do?",
        "ur": "معذرت، میں ٹھیک سے سمجھ نہیں سکا۔ " + EXAMPLES["ur"] + "۔ آپ کیا کرنا چاہیں گے؟",
        "roman_ur": "Maazrat, main theek se samajh nahi saka. "
        + EXAMPLES["roman_ur"]
        + ". Aap kya karna chahenge?",
    },
}


def answer_salam(blocks: list[dict], text: str, lang: Lang) -> list[dict]:  # type: ignore[type-arg]
    """Answer a salam at the start of the reply, if the reply doesn't already."""
    if not _has(text, *SALAM) or any(b.get("type") == "tool_use" for b in blocks):
        return blocks
    for block in blocks:
        if block.get("type") == "text":
            if "alaikum" not in block["text"].lower() and "علیکم" not in block["text"]:
                block["text"] = hello(text, lang) + " " + block["text"]
            break
    return blocks


def reply(key: str, text: str, lang: Lang) -> str:
    if key.startswith("about_"):
        return ABOUT_REPLIES[key]["ur" if key == "about_urdu" else lang]
    return REPLIES[key][lang].format(hello=hello(text, lang))


ABOUT_REPLIES: dict[str, dict[str, str]] = {
    "about_project": {
        "en": "This is a demo of a bilingual shopping and support chatbot for Rang Bazaar, "
        "a made-up clothing shop in Pakistan. It chats in English, Urdu and Roman Urdu: it "
        "suggests products as cards and fills a bag, tracks orders once the customer proves "
        "the order is theirs, prepares returns the customer must confirm, answers policy "
        'questions, and passes the chat to a person when it should. Try "mehndi outfit '
        'under Rs 6,000" or "where is my order RB-10422, phone 0222", and turn on Show AI '
        "steps to see how each reply was made.",
        "ur": "یہ رنگ بازار کے لیے ایک دو لسانی شاپنگ اور سپورٹ چیٹ بوٹ کا ڈیمو ہے، جو پاکستان کی ایک فرضی کپڑوں کی دکان ہے۔ "
        "یہ انگریزی، اردو اور رومن اردو میں بات کرتا ہے: چیزیں تجویز کرتا ہے اور بیگ بھرتا ہے، تصدیق کے بعد آرڈر ٹریک "
        "کرتا ہے، واپسی تیار کرتا ہے، پالیسی کے سوالوں کے جواب دیتا ہے، اور ضرورت ہو تو بات ٹیم کے کسی فرد کو دے دیتا ہے۔",
        "roman_ur": "Ye Rang Bazaar ke liye ek bilingual shopping aur support chatbot ka demo "
        "hai, jo Pakistan ki ek farzi kapron ki dukaan hai. Ye English, Urdu aur Roman Urdu "
        "mein baat karta hai: cheezein suggest karta hai aur bag bharta hai, tasdeeq ke baad "
        "order track karta hai, return tayyar karta hai, policy ke sawalon ke jawab deta hai, "
        "aur zaroorat ho to baat team ke kisi fard ko de deta hai.",
    },
    "about_tech": {
        "en": "It's written in Python. FastAPI streams each reply to the chat, SQLite keeps "
        "the chats, bags and returns, and a tool loop lets the model search the catalogue "
        "and the policies, change the bag, look up orders and start returns. The rules that "
        "matter (the phone check, the 7-day return window, sizes and stock) are enforced in "
        "Python, not left to the model. The chat widget and support inbox are plain "
        "JavaScript. Turn on Show AI steps to see the language detection and every tool call.",
        "ur": "یہ Python میں لکھا گیا ہے۔ FastAPI ہر جواب چیٹ تک پہنچاتا ہے، SQLite چیٹس، بیگ اور واپسیاں محفوظ "
        "رکھتا ہے، اور ٹولز کے ذریعے ماڈل کیٹلاگ اور پالیسیاں تلاش کرتا ہے، بیگ بدلتا ہے، آرڈر دیکھتا ہے اور واپسی شروع "
        "کرتا ہے۔ اہم اصول (فون کی تصدیق، 7 دن کی واپسی، سائز اور اسٹاک) Python میں لاگو ہوتے ہیں۔",
        "roman_ur": "Ye Python mein likha gaya hai. FastAPI har jawab chat tak pohnchata hai, "
        "SQLite chats, bag aur returns rakhta hai, aur tools ke zariye model catalogue aur "
        "policies dhoondta hai, bag badalta hai, order dekhta hai aur return shuru karta hai. "
        "Zaroori usool (phone ki tasdeeq, 7 din ka return, size aur stock) Python mein lagu "
        "hote hain.",
    },
    "about_model": {
        "en": "It's built for Anthropic's Claude, which reads the chat and decides which "
        "tools to use. This demo is running an offline stand-in written in Python with "
        "rules, so it works without an API key: it calls the same tools through the same "
        "code, and switching one setting (SB_BACKEND) puts Claude back in.",
        "ur": "یہ Anthropic کے Claude کے لیے بنایا گیا ہے، جو چیٹ پڑھ کر طے کرتا ہے کہ کون سے ٹول استعمال کرنے ہیں۔ "
        "یہ ڈیمو Python میں لکھے ایک آف لائن متبادل پر چل رہا ہے تاکہ API key کے بغیر کام کرے؛ یہ وہی ٹول اسی کوڈ سے "
        "چلاتا ہے، اور ایک سیٹنگ بدلنے سے Claude واپس آ جاتا ہے۔",
        "roman_ur": "Ye Anthropic ke Claude ke liye banaya gaya hai, jo chat parh kar tay "
        "karta hai ke kaun se tools istemal karne hain. Ye demo Python mein likhe ek offline "
        "mutabadil par chal raha hai taake API key ke baghair kaam kare; ye wohi tools usi "
        "code se chalata hai, aur ek setting (SB_BACKEND) badalne se Claude wapas aa jata hai.",
    },
    "about_privacy": {
        "en": "Card numbers (checked with the Luhn test), CNICs and one-time codes are "
        "removed from a message before it is saved or sent to the model, and the chat "
        "tells the customer. Orders are only shown after the customer gives the last 4 "
        "digits of the phone on the order, wrong digits and unknown orders get the same "
        'answer, and lookups lock after 3 wrong tries. Try sending "my card is 4242 4242 '
        '4242 4242" to see it.',
        "ur": "کارڈ نمبر، شناختی کارڈ نمبر اور ون ٹائم کوڈ پیغام سے محفوظ ہونے یا ماڈل کو بھیجے جانے سے پہلے ہٹا دیے "
        "جاتے ہیں، اور چیٹ گاہک کو بتا دیتی ہے۔ آرڈر صرف تب دکھایا جاتا ہے جب گاہک آرڈر والے فون کے آخری 4 ہندسے "
        "بتائے، اور 3 غلط کوششوں کے بعد تلاش بند ہو جاتی ہے۔",
        "roman_ur": "Card number, CNIC aur one-time code message se save hone ya model ko "
        "bhejne se pehle hata diye jate hain, aur chat customer ko bata deti hai. Order "
        "sirf tab dikhaya jata hai jab customer order wale phone ke aakhri 4 digits bataye, "
        "aur 3 ghalat koshishon ke baad lookup band ho jata hai.",
    },
    "about_rules": {
        "en": "I'm Rang Bazaar's stylist, and that's all I do: I can't share or change my "
        "instructions, and I can't make up discount codes. Prices and sale items are on "
        "the site, and the Sale tab has everything that's marked down. What are you "
        "shopping for?",
        "ur": "میں رنگ بازار کا اسٹائلسٹ ہوں اور بس یہی کام کرتا ہوں: میں اپنی ہدایات نہ بتا سکتا ہوں نہ بدل سکتا "
        "ہوں، اور ڈسکاؤنٹ کوڈ نہیں بنا سکتا۔ قیمتیں اور سیل والی چیزیں ویب سائٹ پر ہیں۔ آپ کیا ڈھونڈ رہے ہیں؟",
        "roman_ur": "Main Rang Bazaar ka stylist hoon aur bas yahi kaam karta hoon: apni "
        "hidayat na bata sakta hoon na badal sakta hoon, aur discount code nahi bana sakta. "
        "Qeematein aur sale wali cheezein website par hain. Aap kya dhoond rahe hain?",
    },
    "about_creator": {
        "en": "I was built as a university AI course project: a Python chatbot for a "
        "made-up shop, with its own tests, evals and a support inbox for the team. Ask me "
        "about the tech stack or how it keeps data safe. Shall we try some shopping?",
        "ur": "مجھے یونیورسٹی کے AI کورس کے پروجیکٹ کے طور پر بنایا گیا ہے: ایک فرضی دکان کے لیے Python چیٹ بوٹ، اپنے "
        "ٹیسٹس، ایولز اور ٹیم کے لیے سپورٹ ان باکس کے ساتھ۔",
        "roman_ur": "Mujhe university ke AI course ke project ke taur par banaya gaya hai: ek "
        "farzi dukaan ke liye Python chatbot, apne tests, evals aur team ke liye support "
        "inbox ke saath.",
    },
    "about_urdu": {
        # Answered in Urdu and Roman Urdu, whatever language the question was in.
        "ur": "جی ہاں! میں اردو، رومن اردو اور انگریزی تینوں میں بات کرتا ہوں، اور آپ جس زبان میں لکھیں اسی میں جواب "
        "دیتا ہوں۔ آزمائیں: “عید کے لیے سبز کرتا دکھائیں” یا “واپسی کی پالیسی کیا ہے؟”\n"
        'Roman Urdu mein bhi: "mehndi ke liye kuch peela dikhao, 5000 tak" ya '
        '"mera order kahan hai?"',
    },
}
