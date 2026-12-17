"""The bot's tools: their schemas for the model, and the code that runs them.

Every tool input is validated with pydantic before it runs, because streamed tool
inputs can arrive truncated. Every rule that matters (who may see an order, whether a
return is allowed, whether the customer agreed) is enforced here, not in the prompt.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import catalog
from .config import Settings
from .policies import PolicySearch
from .shop import OrderBook, normalize_order_id, public_view, return_eligibility
from .store import Store

HandoffReason = Literal[
    "customer_asked",
    "cancellation",
    "address_change",
    "exchange",
    "damaged_or_wrong_item",
    "missing_parcel",
    "payment_problem",
    "complaint",
    "verification_locked",
    "out_of_scope",
    "other",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchPoliciesInput(_Strict):
    query: str = Field(min_length=1, max_length=300)


class LookupOrderInput(_Strict):
    order_id: str = Field(min_length=1, max_length=40)
    phone_last4: str = Field(max_length=12)


class StartReturnInput(_Strict):
    order_id: str = Field(min_length=1, max_length=40)
    sku: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=1, max_length=300)


class ConfirmReturnInput(_Strict):
    return_id: str = Field(min_length=1, max_length=20)


class HandoffInput(_Strict):
    reason: HandoffReason
    summary: str = Field(min_length=1, max_length=600)


SizeChoice = Literal["", "XS", "S", "M", "L", "XL"]


class SearchProductsInput(_Strict):
    query: str = Field(min_length=1, max_length=300)
    max_price: int = Field(ge=0, le=1_000_000)
    size: SizeChoice
    skip: int = Field(ge=0, le=20)
    exclude_ids: list[str] = Field(max_length=24)


class AddToBagInput(_Strict):
    product_id: str = Field(min_length=1, max_length=10)
    size: str = Field(max_length=12)
    quantity: int = Field(ge=1, le=5)


class RemoveFromBagInput(_Strict):
    product_id: str = Field(min_length=1, max_length=10)


class ViewBagInput(_Strict):
    pass


INPUT_MODELS: dict[str, type[_Strict]] = {
    "search_products": SearchProductsInput,
    "add_to_bag": AddToBagInput,
    "remove_from_bag": RemoveFromBagInput,
    "view_bag": ViewBagInput,
    "search_policies": SearchPoliciesInput,
    "lookup_order": LookupOrderInput,
    "start_return": StartReturnInput,
    "confirm_return": ConfirmReturnInput,
    "handoff_to_human": HandoffInput,
}


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_products",
        "description": (
            "Find products in Rang Bazaar's catalog for what the customer wants: an occasion "
            "(wedding, mehndi, eid, office, winter...), a colour, a type of piece, a fabric, "
            "who it is for, a budget or a size. Pass the customer's wish as the query, in "
            "their own words or in English. Use it for any shopping request, any question "
            "about a product, its price or its stock, and to suggest alternatives. The chat "
            "shows the results to the customer as cards with price, sizes in stock and an "
            "add-to-bag button. Never mention a product this tool did not return."
        ),
        "input_schema": _schema(
            {
                "query": {"type": "string", "description": "What the customer wants."},
                "max_price": {
                    "type": "integer",
                    "description": "Budget in rupees, or 0 if they gave none.",
                },
                "size": {
                    "type": "string",
                    "enum": list(get_args(SizeChoice)),
                    "description": "A size they need, or ''.",
                },
                "skip": {
                    "type": "integer",
                    "description": "0, or how many results to skip to show more.",
                },
                "exclude_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Product ids to leave out, such as ones already shown "
                    "when the customer asks for something different; or [].",
                },
            },
            ["query", "max_price", "size", "skip", "exclude_ids"],
        ),
    },
    {
        "name": "add_to_bag",
        "description": (
            "Put a product in the customer's bag, only when they ask for it. Needs a size "
            "for kurtas, trousers and sets; pass '' for one-size pieces like shawls and "
            "dupattas. If the size is missing or out of stock, ask the customer which "
            "size they want. Returns the bag with its total and delivery charge."
        ),
        "input_schema": _schema(
            {
                "product_id": {"type": "string", "description": "For example P07."},
                "size": {"type": "string", "description": "XS, S, M, L, XL, or ''."},
                "quantity": {"type": "integer", "description": "1 to 5."},
            },
            ["product_id", "size", "quantity"],
        ),
    },
    {
        "name": "remove_from_bag",
        "description": "Take a product out of the customer's bag, when they ask.",
        "input_schema": _schema(
            {"product_id": {"type": "string", "description": "For example P07."}},
            ["product_id"],
        ),
    },
    {
        "name": "view_bag",
        "description": (
            "Show what is in the customer's bag, with the subtotal, delivery charge and total."
        ),
        "input_schema": _schema({}, []),
    },
    {
        "name": "search_policies",
        "description": (
            "Search Rang Bazaar's policy pages: delivery, returns, refunds, exchanges, sizes, "
            "payments, order changes, fabric care, support hours. Use it before answering any "
            "question about how the shop works. Write the query in English, even when the "
            "customer writes in Urdu or Roman Urdu. Returns the best matching sections with ids."
        ),
        "input_schema": _schema(
            {"query": {"type": "string", "description": "Short English search query."}},
            ["query"],
        ),
    },
    {
        "name": "lookup_order",
        "description": (
            "Look up one order. Needs the order number and the last 4 digits of the phone "
            "number on the order, both given by the customer in this chat. Never guess or "
            "reuse digits. If the order was already verified earlier in this chat, pass an "
            "empty string for phone_last4. Too many wrong attempts lock lookups for this chat."
        ),
        "input_schema": _schema(
            {
                "order_id": {"type": "string", "description": "For example RB-10421."},
                "phone_last4": {"type": "string", "description": "Exactly 4 digits, or ''."},
            },
            ["order_id", "phone_last4"],
        ),
    },
    {
        "name": "start_return",
        "description": (
            "Prepare a return request for one item of an order that was verified in this chat. "
            "This only creates a draft and checks the return rules. After it succeeds, tell "
            "the customer what will happen and ask them to reply yes to confirm. Do not call "
            "confirm_return in the same turn."
        ),
        "input_schema": _schema(
            {
                "order_id": {"type": "string"},
                "sku": {"type": "string", "description": "The item's sku from lookup_order."},
                "reason": {"type": "string", "description": "The customer's reason, in English."},
            },
            ["order_id", "sku", "reason"],
        ),
    },
    {
        "name": "confirm_return",
        "description": (
            "Submit a drafted return after the customer has clearly said yes to it in their "
            "latest message. The server checks the customer's latest message itself and "
            "refuses if it is not a clear yes."
        ),
        "input_schema": _schema(
            {"return_id": {"type": "string", "description": "For example RT-1A2B3C."}},
            ["return_id"],
        ),
    },
    {
        "name": "handoff_to_human",
        "description": (
            "Hand the chat to a human support agent. Use it when the customer asks for a "
            "person, for cancellations, address changes, exchanges, damaged or wrong items, "
            "missing parcels, payment problems, complaints, locked verification, or anything "
            "the policies do not cover. The summary is for the agent: in English, with the "
            "order number if known and what the customer wants. Never include phone digits."
        ),
        "input_schema": _schema(
            {
                "reason": {"type": "string", "enum": list(get_args(HandoffReason))},
                "summary": {"type": "string"},
            },
            ["reason", "summary"],
        ),
    },
]

for _tool in TOOLS:
    _tool["strict"] = True
    _tool["eager_input_streaming"] = True


# Both alternatives sit inside \b...\b: Python's \b works for Urdu letters too, and without
# it "ہا" matched inside words like "کہاں" (where) and "یہاں" (here).
_YES = re.compile(
    r"\b(yes|yeah|yep|yup|ok|okay|sure|confirm|confirmed|go ahead|please do|haan|han|haa|ha|"
    r"ji|jee|g|theek|thik|bilkul|kar\s*do|kardo|karden|kar\s*dein|zaroor"
    r"|جی|ہاں|ہا|ٹھیک|بالکل|کر\s*دیں|کردیں|ضرور)\b",
    re.IGNORECASE,
)
_NO = re.compile(
    r"\b(no|nope|not|don'?t|nahi|nahin|nai|mat|cancel|wait|ruko|ruk"
    r"|نہیں|مت|رکیں|رکو)\b",
    re.IGNORECASE,
)
# A question or a condition is not agreement: "is it okay?", "kya yeh sure hai",
# "ok but first tell me the size", "yes if it's free".
_HEDGE = re.compile(
    r"[?؟]|\b(what|where|when|why|how|which|who|if|but|first|kya|kia|kahan|kab|kaise|kyun|kyon"
    r"|agar|lekin|magar|pehle|کیا|کہاں|کب|کیسے|کیوں|اگر|لیکن|مگر|پہلے)\b",
    re.IGNORECASE,
)


_PHONE = re.compile(r"(?:\+?92[\s\-]?|0)3\d{2}[\s\-]?\d{7}")


def is_clear_yes(text: str) -> bool:
    """A short, unambiguous agreement in English, Urdu or Roman Urdu."""
    text = text.strip()
    if not text or len(text) > 80:
        return False
    return bool(_YES.search(text)) and not _NO.search(text) and not _HEDGE.search(text)


@dataclass
class ToolContext:
    conv_id: str
    store: Store
    orders: OrderBook
    policies: PolicySearch
    settings: Settings
    today: date


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False
    handoff: bool = False


def _ok(payload: dict[str, Any], handoff: bool = False) -> ToolOutcome:
    return ToolOutcome(json.dumps(payload, ensure_ascii=False), handoff=handoff)


def _err(message: str, **extra: Any) -> ToolOutcome:
    return ToolOutcome(json.dumps({"error": message, **extra}, ensure_ascii=False), True)


def validate_input(name: str, raw: Any) -> BaseModel:
    model = INPUT_MODELS.get(name)
    if model is None:
        raise ValueError(f"unknown tool {name!r}")
    if not isinstance(raw, dict):
        raise ValueError("tool input must be an object")
    return model.model_validate(raw)


def run_tool(name: str, raw_input: Any, ctx: ToolContext) -> ToolOutcome:
    try:
        args = validate_input(name, raw_input)
    except (ValidationError, ValueError) as exc:
        return _err("invalid input, check the tool schema and try again", detail=str(exc)[:300])
    if isinstance(args, SearchProductsInput):
        return _search_products(args)
    if isinstance(args, AddToBagInput):
        return _add_to_bag(args, ctx)
    if isinstance(args, RemoveFromBagInput):
        return _remove_from_bag(args, ctx)
    if isinstance(args, ViewBagInput):
        return _ok({"bag": catalog.bag_summary(ctx.store.bag(ctx.conv_id))})
    if isinstance(args, SearchPoliciesInput):
        return _search_policies(args, ctx)
    if isinstance(args, LookupOrderInput):
        return _lookup_order(args, ctx)
    if isinstance(args, StartReturnInput):
        return _start_return(args, ctx)
    if isinstance(args, ConfirmReturnInput):
        return _confirm_return(args, ctx)
    if isinstance(args, HandoffInput):
        return _handoff(args, ctx)
    return _err(f"unknown tool {name!r}")  # pragma: no cover


def _search_products(args: SearchProductsInput) -> ToolOutcome:
    wish = catalog.parse_wish(args.query)
    if args.max_price:
        wish.max_price = args.max_price
    if args.size:
        wish.size = args.size
    found = catalog.search(wish, limit=4 + args.skip, exclude=tuple(args.exclude_ids))
    found["results"] = found["results"][args.skip :]
    found["skipped"] = args.skip
    return _ok(found)


def _add_to_bag(args: AddToBagInput, ctx: ToolContext) -> ToolOutcome:
    product = catalog.by_id(args.product_id)
    if product is None:
        return _err("unknown_product", note="Use an id that search_products returned.")
    in_stock = [s for s, n in product.sizes.items() if n > 0]
    if product.one_size:
        size = next(iter(product.sizes))
    else:
        size = args.size.strip().upper()
        if not size:
            return _err("size_needed", product=product.name, sizes_in_stock=in_stock)
        if not product.in_stock(size):
            return _err(
                "size_out_of_stock", product=product.name, size=size, sizes_in_stock=in_stock
            )
    if not in_stock:
        return _err("sold_out", product=product.name)
    ctx.store.bag_add(ctx.conv_id, product.id, size, args.quantity)
    return _ok(
        {
            "added": {"id": product.id, "name": product.name, "size": size},
            "bag": catalog.bag_summary(ctx.store.bag(ctx.conv_id)),
        }
    )


def _remove_from_bag(args: RemoveFromBagInput, ctx: ToolContext) -> ToolOutcome:
    product = catalog.by_id(args.product_id)
    if product is None or not ctx.store.bag_remove(ctx.conv_id, product.id):
        return _err("not_in_bag")
    return _ok({"removed": product.name, "bag": catalog.bag_summary(ctx.store.bag(ctx.conv_id))})


def _search_policies(args: SearchPoliciesInput, ctx: ToolContext) -> ToolOutcome:
    hits = ctx.policies.search(args.query, k=3)
    if not hits:
        return _ok({"results": [], "note": "Nothing matched. Do not guess; offer a person."})
    return _ok(
        {
            "results": [
                {"id": s.id, "page": s.page, "heading": s.heading, "text": s.text, "score": score}
                for s, score in hits
            ]
        }
    )


def _lookup_order(args: LookupOrderInput, ctx: ToolContext) -> ToolOutcome:
    conv = ctx.store.get_conversation(ctx.conv_id)
    assert conv is not None
    limit = ctx.settings.max_failed_verifications
    if conv.failed_verifications >= limit:
        return _err("locked", note="Too many failed attempts. Offer to hand over to a person.")
    order_id = normalize_order_id(args.order_id)
    if order_id is None:
        return _err("bad_order_number", note="Order numbers look like RB-10421.")
    if order_id in conv.verified_orders and not args.phone_last4.strip():
        order = ctx.orders.get(order_id)
    else:
        order = ctx.orders.verify(order_id, args.phone_last4)
    if order is None:
        failed = ctx.store.add_failed_verification(ctx.conv_id)
        return _err(
            "not_verified",
            note="The order number and phone digits do not match an order. Do not say which "
            "part was wrong.",
            attempts_left=max(0, limit - failed),
        )
    ctx.store.add_verified_order(ctx.conv_id, order.id)
    view = public_view(order, ctx.today, ctx.settings.return_window_days)
    if open_returns := ctx.store.returns_for(order.id):
        view["return_requests"] = [
            {"id": r["id"], "sku": r["sku"], "status": r["status"]} for r in open_returns
        ]
    view["today"] = ctx.today.isoformat()
    return _ok(view)


def _verified_order(order_id: str, ctx: ToolContext) -> str | None:
    conv = ctx.store.get_conversation(ctx.conv_id)
    norm = normalize_order_id(order_id)
    if conv is None or norm is None or norm not in conv.verified_orders:
        return None
    return norm


def _start_return(args: StartReturnInput, ctx: ToolContext) -> ToolOutcome:
    order_id = _verified_order(args.order_id, ctx)
    if order_id is None:
        return _err("order_not_verified", note="Look the order up with lookup_order first.")
    order = ctx.orders.get(order_id)
    assert order is not None
    check = return_eligibility(order, args.sku, ctx.today, ctx.settings.return_window_days)
    if not check.allowed:
        return _err(
            check.reason,
            exchange_possible=check.exchange_only,
            note="Explain the rule kindly. For an exchange, offer a person.",
        )
    if any(r["sku"] == args.sku.upper() for r in ctx.store.returns_for(order_id)):
        return _err("return_already_requested")
    last = ctx.store.last_customer_message(ctx.conv_id)
    item = order.item(args.sku)
    assert item is not None
    return_id = ctx.store.create_return(
        ctx.conv_id, order_id, item.sku, args.reason, last[0] if last else 0
    )
    cod = order.payment_method == "cash on delivery"
    refund_to = "bank transfer" if cod else order.payment_method
    return _ok(
        {
            "return_id": return_id,
            "status": "draft",
            "item": item.name,
            "size": item.size,
            "refund_rs": item.price * item.qty,
            "refund_to": refund_to,
            "refund_note": "A support agent will call to take bank details. Never ask for them "
            "in chat."
            if cod
            else "Refunds take 5 to 7 working days after approval.",
            "days_left_in_window": check.days_left,
            "next_step": "Ask the customer to reply yes to confirm. A support agent approves it "
            "and books a courier pickup within 2 working days.",
        }
    )


def _confirm_return(args: ConfirmReturnInput, ctx: ToolContext) -> ToolOutcome:
    ret = ctx.store.get_return(args.return_id.strip().upper())
    if ret is None or ret["conv_id"] != ctx.conv_id:
        return _err("unknown_return")
    if ret["status"] != "draft":
        return _err("not_a_draft", status=ret["status"])
    last = ctx.store.last_customer_message(ctx.conv_id)
    if last is None or last[0] <= ret["created_after_message"] or not is_clear_yes(last[1]):
        return _err(
            "customer_has_not_confirmed",
            note="Ask the customer to reply yes. Do not confirm on their behalf.",
        )
    ctx.store.set_return_status(ret["id"], "pending")
    return _ok({"return_id": ret["id"], "status": "pending_agent_approval"})


def _handoff(args: HandoffInput, ctx: ToolContext) -> ToolOutcome:
    conv = ctx.store.get_conversation(ctx.conv_id)
    summary = _PHONE.sub("[phone removed]", args.summary)
    ticket = ctx.store.open_ticket(
        ctx.conv_id, args.reason, summary, conv.language if conv else None
    )
    ctx.store.set_status(ctx.conv_id, "waiting_agent")
    return _ok(
        {
            "ticket": ticket,
            "status": "waiting_for_agent",
            "note": "Tell the customer a person will reply here during support hours "
            "(10 am to 8 pm, Monday to Saturday). Do not promise a time.",
        },
        handoff=True,
    )
