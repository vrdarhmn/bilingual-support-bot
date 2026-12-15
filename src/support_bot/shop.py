"""The demo shop's order book and the business rules the bot must not get wrong.

Rules live here, in plain code, rather than in the prompt: the model decides *what*
to look up, but whether a return is allowed is computed, never guessed.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from importlib import resources
from typing import Any, Literal

Status = Literal["processing", "dispatched", "delivered", "cancelled"]
Clock = Callable[[], date]

MAJOR_CITIES = frozenset({"karachi", "lahore", "islamabad"})
_ORDER_ID = re.compile(r"^\s*(?:rb)?[\s\-#]*(\d{5})\s*$", re.IGNORECASE)


def today() -> date:
    return date.today()


@dataclass(frozen=True)
class Item:
    sku: str
    name: str
    size: str
    qty: int
    price: int
    sale: bool = False
    final_sale: bool = False


@dataclass(frozen=True)
class Order:
    id: str
    first_name: str
    city: str
    phone: str
    status: Status
    payment_method: str
    placed: date
    items: tuple[Item, ...]
    courier: str | None = None
    tracking: str | None = None
    dispatched: date | None = None
    delivered: date | None = None

    @property
    def subtotal(self) -> int:
        return sum(i.price * i.qty for i in self.items)

    @property
    def delivery_charge(self) -> int:
        return 0 if self.subtotal >= 3000 else 250

    @property
    def total(self) -> int:
        return self.subtotal + self.delivery_charge

    def item(self, sku: str) -> Item | None:
        sku = sku.strip().upper()
        return next((i for i in self.items if i.sku.upper() == sku), None)


def normalize_order_id(raw: str) -> str | None:
    """Accept 'RB-10421', 'rb10421', '#10421' or '10421'. Return 'RB-10421' or None."""
    m = _ORDER_ID.match(raw or "")
    return f"RB-{m.group(1)}" if m else None


def phone_last4(phone: str) -> str:
    return re.sub(r"\D", "", phone)[-4:]


def add_working_days(start: date, days: int) -> date:
    """Couriers do not deliver on Sundays."""
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() != 6:
            days -= 1
    return d


def expected_delivery(order: Order) -> tuple[date, date] | None:
    if order.dispatched is None or order.status != "dispatched":
        return None
    lo, hi = (2, 4) if order.city.lower() in MAJOR_CITIES else (4, 7)
    return add_working_days(order.dispatched, lo), add_working_days(order.dispatched, hi)


@dataclass(frozen=True)
class ReturnCheck:
    allowed: bool
    reason: str
    days_left: int | None = None
    exchange_only: bool = False


def return_eligibility(order: Order, sku: str, now: date, window_days: int = 7) -> ReturnCheck:
    item = order.item(sku)
    if item is None:
        return ReturnCheck(False, "item_not_in_order")
    if order.status != "delivered" or order.delivered is None:
        return ReturnCheck(False, f"order_is_{order.status}")
    if item.final_sale:
        return ReturnCheck(False, "final_sale")
    days_since = (now - order.delivered).days
    days_left = window_days - days_since
    if days_left < 0:
        return ReturnCheck(False, "outside_return_window", days_left=0)
    if item.sale:
        return ReturnCheck(
            False, "sale_item_exchange_only", days_left=days_left, exchange_only=True
        )
    return ReturnCheck(True, "eligible", days_left=days_left)


def public_view(order: Order, now: date, window_days: int = 7) -> dict[str, Any]:
    """What a verified customer may see. No phone number, no address, no surname."""
    view: dict[str, Any] = {
        "order_id": order.id,
        "first_name": order.first_name,
        "city": order.city,
        "status": order.status,
        "placed_on": order.placed.isoformat(),
        "payment_method": order.payment_method,
        "items": [
            {
                "sku": i.sku,
                "name": i.name,
                "size": i.size,
                "qty": i.qty,
                "price_rs": i.price,
                "sale_item": i.sale,
                "final_sale": i.final_sale,
            }
            for i in order.items
        ],
        "delivery_charge_rs": order.delivery_charge,
        "total_rs": order.total,
    }
    if order.courier:
        view["courier"] = order.courier
        view["tracking_number"] = order.tracking
    if order.dispatched:
        view["dispatched_on"] = order.dispatched.isoformat()
    if window := expected_delivery(order):
        view["expected_delivery_between"] = [window[0].isoformat(), window[1].isoformat()]
        if now > window[1]:
            view["late"] = True
    if order.delivered:
        view["delivered_on"] = order.delivered.isoformat()
        view["return_window_days_left"] = max(0, window_days - (now - order.delivered).days)
    return view


@dataclass
class OrderBook:
    orders: dict[str, Order] = field(default_factory=dict)

    def get(self, order_id: str) -> Order | None:
        return self.orders.get(order_id)

    def verify(self, order_id: str, last4: str) -> Order | None:
        """Return the order only if the phone digits match. Same answer for 'no such
        order' and 'wrong digits', so the bot can't be used to find valid order ids."""
        order = self.orders.get(order_id)
        digits = re.sub(r"\D", "", last4 or "")
        if order is None or len(digits) != 4 or phone_last4(order.phone) != digits:
            return None
        return order


def _ago(base: date, days: int | None) -> date | None:
    return None if days is None else base - timedelta(days=days)


def load_orders(now: date, raw: dict[str, Any] | None = None) -> OrderBook:
    if raw is None:
        text = resources.files("support_bot").joinpath("data/orders.json").read_text("utf-8")
        raw = json.loads(text)
    book = OrderBook()
    for o in raw["orders"]:
        placed = _ago(now, o["placed_days_ago"])
        assert placed is not None
        book.orders[o["id"]] = Order(
            id=o["id"],
            first_name=o["first_name"],
            city=o["city"],
            phone=o["phone"],
            status=o["status"],
            payment_method=o["payment_method"],
            placed=placed,
            items=tuple(Item(**i) for i in o["items"]),
            courier=o.get("courier"),
            tracking=o.get("tracking"),
            dispatched=_ago(now, o.get("dispatched_days_ago")),
            delivered=_ago(now, o.get("delivered_days_ago")),
        )
    return book
