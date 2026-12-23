"""The shopping stylist: the catalog, its tools, the cards the chat draws, and the API."""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from support_bot.catalog import bag_summary, by_id, load_catalog, parse_wish, search
from support_bot.demo_model import DemoBackend
from support_bot.engine import cards_for
from support_bot.store import Store
from support_bot.tools import ToolContext, run_tool
from tests.conftest import collect, reply_text


def call(name: str, ctx: ToolContext, **args: Any) -> tuple[dict[str, Any], bool]:
    out = run_tool(name, args, ctx)
    return json.loads(out.content), out.is_error


# --- the catalog ------------------------------------------------------------------------


def test_catalog_is_complete_and_consistent() -> None:
    products = load_catalog()
    assert len(products) == 24
    assert len({p.id for p in products}) == 24
    for p in products:
        assert p.price > 0 and (p.was is None or p.was > p.price), p.id
        assert p.sizes and 0 < p.rating <= 5, p.id
    assert by_id("P01") is not None and by_id("P99") is None


def test_wishes_are_read_in_three_languages() -> None:
    en = parse_wish("I need a mehndi outfit under Rs 6,000 in size M")
    assert en.occasions == {"mehndi"} and en.max_price == 6000 and en.size == "M"
    roman = parse_wish("shaadi ke liye peela kurta 5k tak")
    assert "wedding" in roman.occasions and "yellow" in roman.colours
    assert roman.categories == {"kurta"} and roman.max_price == 5000
    urdu = parse_wish("عید کے لیے سبز کرتا")
    assert "eid" in urdu.occasions and "green" in urdu.colours and urdu.categories == {"kurta"}
    assert parse_wish("gift for my father").who == "men"


def test_search_respects_the_budget_and_says_what_it_missed() -> None:
    found = search(parse_wish("mehndi outfit under Rs 6,000"), limit=4)
    assert found["results"]
    assert all(r["price"] <= 6000 for r in found["results"])
    # Nothing that cheap: the closest pieces, with a note instead of nothing.
    tight = search(parse_wish("wedding kurta under Rs 500"), limit=4)
    assert tight["results"] and tight["note"] == "nothing_in_budget"


def test_bag_summary_adds_delivery_below_the_free_threshold() -> None:
    small = bag_summary([("P08", "S", 1)])
    assert small["delivery"] == 250 and small["total"] == small["subtotal"] + 250
    assert small["free_delivery_gap"] == 3000 - small["subtotal"]
    big = bag_summary([("P16", "M", 3)])
    assert big["delivery"] == 0 and not big["cash_on_delivery_ok"]
    assert bag_summary([])["total"] == 0


# --- the tools --------------------------------------------------------------------------


def test_search_products_tool_pages_with_skip(ctx: ToolContext) -> None:
    first, err = call(
        "search_products", ctx, query="kurta", max_price=0, size="", skip=0, exclude_ids=[]
    )
    assert not err and len(first["results"]) == 4 and first["more"]
    second, _ = call(
        "search_products", ctx, query="kurta", max_price=0, size="", skip=4, exclude_ids=[]
    )
    assert not {r["id"] for r in first["results"]} & {r["id"] for r in second["results"]}


def test_add_to_bag_checks_size_and_stock(ctx: ToolContext, store: Store) -> None:
    data, err = call("add_to_bag", ctx, product_id="P02", size="", quantity=1)
    assert err and data["error"] == "size_needed" and "M" not in data["sizes_in_stock"]
    data, err = call("add_to_bag", ctx, product_id="P02", size="M", quantity=1)
    assert err and data["error"] == "size_out_of_stock"
    data, err = call("add_to_bag", ctx, product_id="P404", size="M", quantity=1)
    assert err and data["error"] == "unknown_product"
    data, err = call("add_to_bag", ctx, product_id="P02", size="s", quantity=2)
    assert not err and data["added"]["size"] == "S" and data["bag"]["count"] == 2
    # One-size pieces need no size.
    data, err = call("add_to_bag", ctx, product_id="P11", size="", quantity=1)
    assert not err and data["bag"]["count"] == 3
    assert store.bag(ctx.conv_id) == [("P02", "S", 2), ("P11", "One size", 1)]


def test_remove_and_view_bag(ctx: ToolContext) -> None:
    data, err = call("remove_from_bag", ctx, product_id="P01")
    assert err and data["error"] == "not_in_bag"
    call("add_to_bag", ctx, product_id="P01", size="M", quantity=1)
    data, err = call("remove_from_bag", ctx, product_id="P01")
    assert not err and data["bag"]["count"] == 0
    data, err = call("view_bag", ctx)
    assert not err and data["bag"]["items"] == []


def test_bags_belong_to_one_chat(store: Store) -> None:
    a, b = store.create_conversation(), store.create_conversation()
    store.bag_add(a, "P01", "M", 1)
    assert store.bag(b) == []


# --- what the chat draws ----------------------------------------------------------------


def test_cards_come_only_from_successful_stylist_tools() -> None:
    results = json.dumps({"results": [{"id": "P01"}]})
    assert cards_for("search_products", results, False) == {
        "kind": "products",
        "items": [{"id": "P01"}],
    }
    assert cards_for("search_products", json.dumps({"results": []}), False) is None
    assert cards_for("search_products", results, True) is None
    # Asked for a size: the piece comes back so a size can be tapped.
    needed = json.dumps({"error": "size_needed", "product": "Lawn kurta, mint block print"})
    card = cards_for("add_to_bag", needed, True)
    assert card is not None and card["items"][0]["id"] == "P02"
    assert cards_for("add_to_bag", json.dumps({"error": "unknown_product"}), True) is None
    assert cards_for("lookup_order", results, False) is None
    bag = json.dumps({"bag": {"items": [], "count": 0}})
    assert cards_for("view_bag", bag, False) == {"kind": "bag", "items": [], "count": 0}


async def test_a_shopping_chat_from_suggestion_to_bag(make_engine, store: Store) -> None:  # type: ignore[no-untyped-def]
    engine = make_engine(DemoBackend())
    conv = store.create_conversation()
    events = await collect(engine, conv, "I need a mehndi outfit under Rs 6,000")
    cards = [e for e in events if e["type"] == "cards"]
    assert cards and cards[0]["kind"] == "products"
    first = cards[0]["items"][0]
    assert "mehndi" in reply_text(events).lower()

    events = await collect(engine, conv, "add the first one")
    bag = next(e for e in events if e["type"] == "cards")
    assert bag["kind"] == "bag" and bag["items"][0]["id"] == first["id"]
    assert store.bag(conv)[0][0] == first["id"]

    events = await collect(engine, conv, "something cheaper")
    cheaper = next(e for e in events if e["type"] == "cards")["items"]
    shown = [c["price"] for c in cards[0]["items"]]
    assert all(c["price"] < min(shown) for c in cheaper)
    # The cards are kept with the chat, so they come back when the page reloads.
    kept = [m for m in store.display_messages(conv) if m["sender"] == "cards"]
    assert len(kept) == 3


async def test_the_stylist_asks_for_a_missing_size(make_engine, store: Store) -> None:  # type: ignore[no-untyped-def]
    engine = make_engine(DemoBackend())
    conv = store.create_conversation()
    await collect(engine, conv, "mehndi ke liye kuch peela chahiye 6k tak")
    events = await collect(engine, conv, "doosra wala le lo")
    assert "size" in reply_text(events).lower()
    events = await collect(engine, conv, "M")
    assert any(e["type"] == "cards" and e["kind"] == "bag" for e in events)
    assert store.bag(conv)[0][1] == "M"


async def test_policy_questions_that_name_a_product_get_the_policy(
    make_engine, store: Store
) -> None:  # type: ignore[no-untyped-def]
    engine = make_engine(DemoBackend())
    for question in ("How do I wash a khaddar shawl?", "Can I return the coral lawn kurta?"):
        events = await collect(engine, store.create_conversation(), question)
        assert not any(e["type"] == "cards" for e in events), question
        assert any(e.get("name") == "search_policies" for e in events), question


# --- the API ----------------------------------------------------------------------------


def test_products_and_bag_endpoints(client: TestClient) -> None:
    products = client.get("/api/products").json()["products"]
    assert len(products) == 24 and {"id", "name", "price", "sizes", "category"} <= set(products[0])
    conv = client.post("/api/conversations").json()["id"]
    assert client.get(f"/api/conversations/{conv}/bag").json()["count"] == 0
    assert client.get("/api/conversations/nope/bag").status_code == 404


@pytest.mark.parametrize(
    ("said", "budget"),
    [
        # Voice input writes amounts as words.
        ("kurta under five thousand", 5000),
        ("kurta under 5 thousand", 5000),
        ("paanch hazar tak", 5000),
        ("\u067e\u0627\u0646\u0686 \u06c1\u0632\u0627\u0631 \u062a\u06a9", 5000),
        ("saadhe teen hazar tak", 3500),
        ("dhai hazar se kam", 2500),
        ("under six thousand five hundred", 6500),
        ("do kurte chahiye", None),
    ],
)
def test_spoken_budgets_are_understood(said: str, budget: int | None) -> None:
    assert parse_wish(said).max_price == budget
