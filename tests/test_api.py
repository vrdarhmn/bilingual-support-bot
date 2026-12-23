import json
import re

from fastapi.testclient import TestClient

from support_bot.api import create_app
from support_bot.config import Settings
from support_bot.demo_model import DemoBackend
from support_bot.engine import Engine
from support_bot.policies import PolicySearch
from support_bot.shop import OrderBook
from support_bot.store import Store
from tests.conftest import TOKEN


def send(client: TestClient, conv: str, text: str) -> list[dict]:  # type: ignore[type-arg]
    r = client.post(f"/api/conversations/{conv}/messages", json={"text": text})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[5:]) for line in r.text.split("\n\n") if line.startswith("data:")]


AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_pages_and_health(client: TestClient) -> None:
    assert "widget.js" in client.get("/").text
    assert "agent.js" in client.get("/agent").text
    assert client.get("/healthz").json()["backend"] == "demo"
    widget = client.get("/static/widget.js")
    assert widget.status_code == 200 and widget.headers["cache-control"] == "no-cache"


def test_widget_never_uses_innerhtml(client: TestClient) -> None:
    unsafe = re.compile(r"\.(inner|outer)HTML\b|insertAdjacentHTML|document\.write|eval\(")
    for path in ("/static/widget.js", "/static/agent.js", "/static/shop.js"):
        assert not unsafe.search(client.get(path).text), path


def test_chat_flow_over_sse(client: TestClient) -> None:
    conv = client.post("/api/conversations").json()
    assert conv["messages"][0]["sender"] == "bot"
    events = send(client, conv["id"], "RB-10422 0222")
    assert any(e["type"] == "tool" for e in events)
    reply = "".join(e["text"] for e in events if e["type"] == "text")
    assert "Leopards" in reply
    shown = client.get(f"/api/conversations/{conv['id']}/messages?after=1").json()
    assert [m["sender"] for m in shown["messages"]] == ["customer", "bot"]


def test_unknown_conversation(client: TestClient) -> None:
    assert client.post("/api/conversations/nope/messages", json={"text": "hi"}).status_code == 404
    assert client.get("/api/conversations/nope/messages").status_code == 404


def test_agent_api_needs_token(client: TestClient) -> None:
    assert client.get("/api/agent/tickets").status_code == 401
    assert (
        client.get("/api/agent/tickets", headers={"Authorization": "Bearer x"}).status_code == 401
    )
    assert client.get("/api/agent/tickets", headers=AUTH).status_code == 200


def test_inbox_off_without_token(store: Store, orders: OrderBook, policies: PolicySearch) -> None:
    settings = Settings(backend="demo", agent_token="")
    engine = Engine(settings, store, orders, policies, DemoBackend())
    c = TestClient(create_app(settings, engine))
    assert c.get("/api/agent/tickets", headers=AUTH).status_code == 503


def test_handoff_agent_reply_and_return_to_bot(client: TestClient) -> None:
    conv = client.post("/api/conversations").json()["id"]
    send(client, conv, "I want to talk to a person")
    tickets = client.get("/api/agent/tickets", headers=AUTH).json()
    assert tickets[0]["conv_id"] == conv and tickets[0]["reason"] == "customer_asked"
    client.post(
        f"/api/agent/conversations/{conv}/reply", json={"text": "Hi, I'm Sara"}, headers=AUTH
    )
    polled = client.get(f"/api/conversations/{conv}/messages").json()
    assert polled["status"] == "with_agent"
    assert polled["messages"][-1] == {
        **polled["messages"][-1],
        "sender": "agent",
        "text": "Hi, I'm Sara",
    }
    send(client, conv, "thanks Sara")  # goes to the agent, not the bot
    client.post(f"/api/agent/conversations/{conv}/return-to-bot", headers=AUTH)
    events = send(client, conv, "delivery charges?")
    assert any(e.get("name") == "search_policies" for e in events)
    client.post(f"/api/agent/conversations/{conv}/close", headers=AUTH)
    assert (
        client.post(
            f"/api/agent/conversations/{conv}/reply", json={"text": "x"}, headers=AUTH
        ).status_code
        == 409
    )


def test_agent_approves_a_return(client: TestClient) -> None:
    conv = client.post("/api/conversations").json()["id"]
    send(client, conv, "RB-10421 0121 I want to return the lawn kurta")
    send(client, conv, "yes")
    pending = client.get("/api/agent/returns?status=pending", headers=AUTH).json()
    assert len(pending) == 1
    rid = pending[0]["id"]
    assert client.post(f"/api/agent/returns/{rid}/approve", headers=AUTH).json() == {
        "status": "approved"
    }
    assert client.post(f"/api/agent/returns/{rid}/approve", headers=AUTH).status_code == 409
    assert client.post(f"/api/agent/returns/{rid}/maybe", headers=AUTH).status_code == 404
    shown = client.get(f"/api/conversations/{conv}/messages").json()["messages"]
    assert "approved" in shown[-1]["text"]


def test_rate_limit(store: Store, orders: OrderBook, policies: PolicySearch) -> None:
    settings = Settings(backend="demo", rate_limit_per_minute=2)
    engine = Engine(settings, store, orders, policies, DemoBackend())
    c = TestClient(create_app(settings, engine))
    assert c.post("/api/conversations").status_code == 200
    assert c.post("/api/conversations").status_code == 200
    assert c.post("/api/conversations").status_code == 429


def test_message_size_is_bounded(client: TestClient) -> None:
    conv = client.post("/api/conversations").json()["id"]
    r = client.post(f"/api/conversations/{conv}/messages", json={"text": "x" * 5000})
    assert r.status_code == 422


def test_rate_limiter_limits_and_forgets_idle_clients() -> None:
    from support_bot.api import RateLimiter

    now = [0.0]
    rl = RateLimiter(2, clock=lambda: now[0])
    assert rl.check("a") and rl.check("a")
    assert not rl.check("a")  # third hit inside the minute is refused
    for i in range(500):
        rl.check(f"visitor-{i}")
    assert len(rl.hits) == 501
    now[0] = 61.0  # a minute later
    assert rl.check("a")  # the window has moved on
    assert set(rl.hits) == {"a"}  # the 500 one-time visitors are forgotten


def test_ai_steps_are_streamed_without_phone_digits(client: TestClient) -> None:
    conv = client.post("/api/conversations").json()["id"]
    events = send(client, conv, "mera order RB-10422 kahan hai? phone 0222")
    analysis = next(e for e in events if e["type"] == "analysis")
    assert analysis["language"] == "roman_ur" and analysis["roman_urdu_words"] >= 2
    result = next(e for e in events if e["type"] == "tool_result")
    assert result == {
        "type": "tool_result",
        "name": "lookup_order",
        "ok": True,
        "summary": "verified RB-10422, status dispatched",
    }
    wrong = send(client, conv, "RB-10421 phone 9999")
    failed = next(e for e in wrong if e["type"] == "tool_result")
    assert not failed["ok"] and "tries left" in failed["summary"]
    steps = json.dumps([e for e in events + wrong if e["type"] in ("analysis", "tool_result")])
    assert "0222" not in steps and "9999" not in steps


def test_insights_need_the_token_and_count_the_chats(client: TestClient) -> None:
    assert client.get("/api/agent/stats").status_code == 401
    client.post("/api/conversations")  # opened but never used: not counted
    conv = client.post("/api/conversations").json()["id"]
    send(client, conv, "RB-10422 0222")
    send(client, conv, "I want to talk to a person")
    stats = client.get("/api/agent/stats", headers=AUTH).json()
    assert stats["conversations"] == 1 and stats["customer_messages"] == 2
    assert stats["tool_calls"] == {"lookup_order": 1, "handoff_to_human": 1}
    assert stats["handoff_reasons"] == {"customer_asked": 1}
    assert stats["languages"] == {"en": 1} and stats["chats_with_verified_order"] == 1


def test_rate_limit_is_per_customer_behind_a_trusted_proxy(
    store: Store, orders: OrderBook, policies: PolicySearch
) -> None:
    """What `sbot serve` sets up: uvicorn's proxy middleware trusting the proxy's address."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    settings = Settings(backend="demo", rate_limit_per_minute=1)
    engine = Engine(settings, store, orders, policies, DemoBackend())
    app = ProxyHeadersMiddleware(create_app(settings, engine), trusted_hosts="testclient")
    c = TestClient(app)  # type: ignore[arg-type]

    def start(customer: str) -> int:
        return c.post("/api/conversations", headers={"X-Forwarded-For": customer}).status_code

    assert start("203.0.113.7") == 200
    assert start("198.51.100.4") == 200  # another customer, own bucket
    assert start("203.0.113.7") == 429  # the first customer is over the limit


def test_serve_passes_trusted_proxies_to_uvicorn(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    import uvicorn

    from support_bot import cli

    seen: dict[str, object] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(kw))
    monkeypatch.setenv("SB_BACKEND", "demo")  # serve() sets it; this restores it afterwards
    monkeypatch.setenv("SB_DB_PATH", str(tmp_path / "bot.db"))
    monkeypatch.setenv("SB_FORWARDED_ALLOW_IPS", "10.0.0.0/8")
    cli.serve(host="0.0.0.0", port=8000, backend="demo")
    assert seen["proxy_headers"] is True
    assert seen["forwarded_allow_ips"] == "10.0.0.0/8"

    monkeypatch.setenv("SB_FORWARDED_ALLOW_IPS", "")
    cli.serve(host="0.0.0.0", port=8000, backend="demo")
    assert seen["forwarded_allow_ips"] is None  # uvicorn's own default (127.0.0.1)
