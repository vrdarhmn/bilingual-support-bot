"""An offline stand-in for the model, so the whole app runs with no API key.

It follows simple keyword rules, calls the same tools through the same engine, and
answers from templates in English, Urdu and Roman Urdu. It is deliberately plain: it
exists so the widget, the inbox, the tool rules and the offline evals can be exercised
end to end. Real conversations use Claude (``SB_BACKEND=anthropic``).
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
from typing import Any

from .language import Lang
from .llm import OnText, TurnResult
from .store import Usage
from .tools import is_clear_yes

_ids = itertools.count(1)
_ORDER = re.compile(r"\b(?:rb[\s\-#]*)?(\d{5})\b", re.IGNORECASE)
_LAST4 = re.compile(r"(?<![\d\-])(\d{4})(?!\d)")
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
    "no_policy": {
        "en": "I couldn't find that in our policies. Would you like me to pass this to a "
        "person on our team?",
        "ur": "مجھے یہ ہماری پالیسیوں میں نہیں ملا۔ کیا میں آپ کی بات ہماری ٹیم تک پہنچا دوں؟",
        "roman_ur": "Mujhe ye hamari policies mein nahi mila. Kya main aap ki baat hamari team "
        "tak pohncha doon?",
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


class DemoBackend:
    """Rule-based offline model. Stateless: it reads everything it needs from history."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self._customer_turns_cache: list[tuple[str, str]] = []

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

    # -- deciding ------------------------------------------------------------------------

    def _decide(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        turns = self._customer_turns(messages)
        self._customer_turns_cache = turns
        text, note = turns[-1] if turns else ("", "")
        lang = _lang_of(note)
        last = messages[-1]
        tools = self._tool_history(messages)
        if any(b.get("type") == "tool_result" for b in last["content"]):
            return self._after_tool(tools[-1], text, lang, tools)
        return self._first_step(text, note, lang, tools)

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

        order_m = _ORDER.search(text)
        rest = _ORDER.sub(" ", text)
        last4_m = _LAST4.search(rest)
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
            return prefix + [{"type": "text", "text": T["need_last4"][lang]}]

        earlier = (
            [t for t, _ in self._customer_turns_cache[:-1]][-1:]
            if self._customer_turns_cache
            else []
        )
        wants_return = _has(text, *RETURN) or (
            bool(earlier) and _has(earlier[0], *RETURN) and not drafts
        )
        if wants_return and verified:
            return prefix + [
                _tool_use("lookup_order", {"order_id": verified[-1], "phone_last4": ""})
            ]
        if _has(text, *RETURN) and not _has(
            text, "policy", "how", "kaise", "کیسے", "kitne", "days", "din", "دن", "sale"
        ):
            return prefix + [{"type": "text", "text": T["need_details"][lang]}]
        if _has(text, *ORDER_WORDS) and not _has(text, "cancel", "how", "kaise", "charge"):
            return prefix + [{"type": "text", "text": T["need_details"][lang]}]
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

        if name == "search_policies":
            results = data.get("results") or []
            if not results:
                return say("no_policy")
            return say("policy", text=results[0]["text"])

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
                lo, hi = data["expected_delivery_between"]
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
                    delivered=data["delivered_on"],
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
