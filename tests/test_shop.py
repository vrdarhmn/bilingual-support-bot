from datetime import date

import pytest

from support_bot.shop import (
    OrderBook,
    add_working_days,
    expected_delivery,
    normalize_order_id,
    public_view,
    return_eligibility,
)
from tests.conftest import TODAY


@pytest.mark.parametrize("raw", ["RB-10421", "rb10421", "#10421", "10421", " RB 10421 "])
def test_normalize_order_id(raw: str) -> None:
    assert normalize_order_id(raw) == "RB-10421"


@pytest.mark.parametrize("raw", ["", "1042", "RB-104211", "AB-10421", "10421; drop"])
def test_normalize_rejects_bad_ids(raw: str) -> None:
    assert normalize_order_id(raw) is None


def test_verify_needs_matching_digits(orders: OrderBook) -> None:
    assert orders.verify("RB-10421", "0121") is not None
    assert orders.verify("RB-10421", "1234") is None
    assert orders.verify("RB-99999", "0121") is None
    assert orders.verify("RB-10421", "121") is None


def test_working_days_skip_sunday() -> None:
    saturday = date(2026, 12, 12)
    assert add_working_days(saturday, 1) == date(2026, 12, 14)  # Monday


def test_expected_delivery_depends_on_city(orders: OrderBook) -> None:
    lahore = expected_delivery(orders.get("RB-10422"))  # type: ignore[arg-type]
    karachi_window = lahore[1] - lahore[0]  # type: ignore[index]
    rawalpindi = expected_delivery(orders.get("RB-10427"))  # type: ignore[arg-type]
    assert rawalpindi[1] - rawalpindi[0] > karachi_window  # type: ignore[index]


def test_return_rules(orders: OrderBook) -> None:
    ok = return_eligibility(orders.get("RB-10421"), "KRT-LWN-014", TODAY)  # type: ignore[arg-type]
    assert ok.allowed and ok.days_left == 4
    sale = return_eligibility(orders.get("RB-10425"), "KRT-SAL-102", TODAY)  # type: ignore[arg-type]
    assert not sale.allowed and sale.exchange_only
    final = return_eligibility(orders.get("RB-10431"), "KRT-SAL-110", TODAY)  # type: ignore[arg-type]
    assert final.reason == "final_sale"
    late = return_eligibility(orders.get("RB-10424"), "KRT-LWN-030", TODAY)  # type: ignore[arg-type]
    assert late.reason == "outside_return_window"
    moving = return_eligibility(orders.get("RB-10422"), "KRT-KHD-021", TODAY)  # type: ignore[arg-type]
    assert moving.reason == "order_is_dispatched"
    missing = return_eligibility(orders.get("RB-10421"), "NOPE", TODAY)  # type: ignore[arg-type]
    assert missing.reason == "item_not_in_order"


def test_public_view_hides_contact_details(orders: OrderBook) -> None:
    view = public_view(orders.get("RB-10421"), TODAY)  # type: ignore[arg-type]
    flat = str(view)
    assert "0300" not in flat and "phone" not in flat
    assert view["total_rs"] == 3740 and view["delivery_charge_rs"] == 0


def test_small_orders_pay_delivery(orders: OrderBook) -> None:
    order = orders.get("RB-10427")
    assert order is not None and order.delivery_charge == 250
