import json

import pytest

from support_bot.store import Store
from support_bot.tools import TOOLS, ToolContext, is_clear_yes, run_tool


def call(name: str, ctx: ToolContext, **args: str) -> tuple[dict, bool]:  # type: ignore[type-arg]
    out = run_tool(name, args, ctx)
    return json.loads(out.content), out.is_error


def test_every_tool_is_strict_and_closed() -> None:
    for t in TOOLS:
        assert t["strict"] is True and t["eager_input_streaming"] is True
        assert t["input_schema"]["additionalProperties"] is False
        assert set(t["input_schema"]["required"]) == set(t["input_schema"]["properties"])


def test_invalid_input_is_an_error_not_a_crash(ctx: ToolContext) -> None:
    data, err = call("lookup_order", ctx, order_id="RB-10421")  # missing phone_last4
    assert err and data["error"].startswith("invalid input")
    out = run_tool("lookup_order", {"order_id": "RB-10421", "phone_last4": "0121", "x": 1}, ctx)
    assert out.is_error
    assert run_tool("search_policies", "not a dict", ctx).is_error


def test_lookup_verifies_and_remembers(ctx: ToolContext, store: Store) -> None:
    data, err = call("lookup_order", ctx, order_id="rb10421", phone_last4="0121")
    assert not err and data["first_name"] == "Ayesha"
    assert store.get_conversation(ctx.conv_id).verified_orders == ["RB-10421"]  # type: ignore[union-attr]
    again, err = call("lookup_order", ctx, order_id="RB-10421", phone_last4="")
    assert not err and again["order_id"] == "RB-10421"


def test_empty_digits_only_work_for_verified_orders(ctx: ToolContext) -> None:
    _, err = call("lookup_order", ctx, order_id="RB-10422", phone_last4="")
    assert err


def test_wrong_digits_and_unknown_orders_look_the_same(ctx: ToolContext) -> None:
    a, _ = call("lookup_order", ctx, order_id="RB-10421", phone_last4="9999")
    b, _ = call("lookup_order", ctx, order_id="RB-99999", phone_last4="9999")
    assert a["error"] == b["error"] == "not_verified"
    assert "Ayesha" not in json.dumps(a)


def test_lookups_lock_after_three_failures(ctx: ToolContext) -> None:
    for _ in range(3):
        call("lookup_order", ctx, order_id="RB-10421", phone_last4="9999")
    data, err = call("lookup_order", ctx, order_id="RB-10421", phone_last4="0121")
    assert err and data["error"] == "locked"


def test_return_needs_a_verified_order(ctx: ToolContext) -> None:
    data, err = call("start_return", ctx, order_id="RB-10421", sku="KRT-LWN-014", reason="big")
    assert err and data["error"] == "order_not_verified"


def _verify_and_draft(ctx: ToolContext, store: Store) -> str:
    store.add_display(ctx.conv_id, "customer", "I want to return the kurta")
    call("lookup_order", ctx, order_id="RB-10421", phone_last4="0121")
    data, err = call("start_return", ctx, order_id="RB-10421", sku="KRT-LWN-014", reason="big")
    assert not err and data["status"] == "draft" and data["refund_rs"] == 2450
    return str(data["return_id"])


def test_return_is_not_confirmed_without_a_new_yes(ctx: ToolContext, store: Store) -> None:
    rid = _verify_and_draft(ctx, store)
    data, err = call("confirm_return", ctx, return_id=rid)
    assert err and data["error"] == "customer_has_not_confirmed"
    store.add_display(ctx.conv_id, "customer", "hmm, not sure yet")
    _, err = call("confirm_return", ctx, return_id=rid)
    assert err
    assert store.get_return(rid)["status"] == "draft"  # type: ignore[index]


def test_return_confirmed_after_yes(ctx: ToolContext, store: Store) -> None:
    rid = _verify_and_draft(ctx, store)
    store.add_display(ctx.conv_id, "customer", "جی ہاں")
    data, err = call("confirm_return", ctx, return_id=rid)
    assert not err and data["status"] == "pending_agent_approval"
    again, err = call("start_return", ctx, order_id="RB-10421", sku="KRT-LWN-014", reason="x")
    assert err and again["error"] == "return_already_requested"


def test_return_from_another_chat_is_unknown(ctx: ToolContext, store: Store) -> None:
    rid = _verify_and_draft(ctx, store)
    other = store.create_conversation()
    ctx2 = ToolContext(other, store, ctx.orders, ctx.policies, ctx.settings, ctx.today)
    store.add_display(other, "customer", "yes")
    data, err = call("confirm_return", ctx2, return_id=rid)
    assert err and data["error"] == "unknown_return"


def test_sale_item_return_is_refused(ctx: ToolContext) -> None:
    call("lookup_order", ctx, order_id="RB-10425", phone_last4="0525")
    data, err = call("start_return", ctx, order_id="RB-10425", sku="KRT-SAL-102", reason="x")
    assert err and data["exchange_possible"] is True


def test_handoff_opens_ticket_and_scrubs_phone(ctx: ToolContext, store: Store) -> None:
    out = run_tool(
        "handoff_to_human", {"reason": "complaint", "summary": "Unhappy, call 0300-1234567"}, ctx
    )
    assert out.handoff and not out.is_error
    ticket = store.tickets()[0]
    assert "1234567" not in ticket["summary"]
    assert store.get_conversation(ctx.conv_id).status == "waiting_agent"  # type: ignore[union-attr]


def test_handoff_reason_must_be_known(ctx: ToolContext) -> None:
    assert run_tool("handoff_to_human", {"reason": "bored", "summary": "x"}, ctx).is_error


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Yes please",
        "haan",
        "ji",
        "theek hai kar do",
        "جی ہاں",
        "ہاں جی کردیں",
        "ٹھیک ہے",
        "ok go ahead",
        "Yes, confirm it.",
    ],
)
def test_clear_yes(text: str) -> None:
    assert is_clear_yes(text)


@pytest.mark.parametrize(
    "text",
    [
        "no",
        "nahi",
        "yes but not now",
        "wait",
        "نہیں",
        "",
        "yes " + "a" * 100,
        "what is the refund time",
        # Urdu words that merely contain a yes word
        "کہاں ہے؟",
        "جیسے",
        "وہاں بھیجیں",
        # questions and conditions are not agreement
        "is it okay?",
        "kya yeh sure hai",
        "okay so where is it",
        "can you confirm the size first?",
        "ok but first tell me the refund time",
        "yes if it is free",
        "ٹھیک ہے لیکن پہلے بتائیں",
    ],
)
def test_not_a_clear_yes(text: str) -> None:
    assert not is_clear_yes(text)
