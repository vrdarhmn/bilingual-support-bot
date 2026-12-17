from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from support_bot.api import create_app
from support_bot.config import Settings
from support_bot.demo_model import DemoBackend
from support_bot.engine import Engine
from support_bot.policies import PolicySearch, load_sections
from support_bot.shop import OrderBook, load_orders
from support_bot.store import Store
from support_bot.tools import ToolContext

TODAY = date(2026, 12, 15)  # a Tuesday
TOKEN = "test-agent-token"


@pytest.fixture
def settings() -> Settings:
    return Settings(backend="demo", db_path=":memory:", agent_token="")  # type: ignore[arg-type]


@pytest.fixture
def store() -> Store:
    return Store(":memory:")


@pytest.fixture
def orders() -> OrderBook:
    return load_orders(TODAY)


@pytest.fixture(scope="session")
def policies() -> PolicySearch:
    return PolicySearch(load_sections())


@pytest.fixture
def conv(store: Store) -> str:
    return store.create_conversation()


@pytest.fixture
def ctx(
    conv: str, store: Store, orders: OrderBook, policies: PolicySearch, settings: Settings
) -> ToolContext:
    return ToolContext(conv, store, orders, policies, settings, TODAY)


@pytest.fixture
def make_engine(store: Store, orders: OrderBook, policies: PolicySearch, settings: Settings):  # type: ignore[no-untyped-def]
    def build(backend, **overrides):  # type: ignore[no-untyped-def]
        s = settings.model_copy(update=overrides)
        return Engine(s, store, orders, policies, backend, clock=lambda: TODAY)

    return build


async def collect(engine: Engine, conv: str, text: str) -> list[dict]:  # type: ignore[type-arg]
    return [ev async for ev in engine.respond(conv, text)]


def reply_text(events: list[dict]) -> str:  # type: ignore[type-arg]
    out = ""
    for ev in events:
        if ev["type"] == "reset":
            out = ""
        elif ev["type"] == "text":
            out += ev["text"]
    return out


@pytest.fixture
def client(store: Store, orders: OrderBook, policies: PolicySearch) -> TestClient:
    settings = Settings(backend="demo", agent_token=TOKEN, rate_limit_per_minute=30)
    engine = Engine(settings, store, orders, policies, DemoBackend(), clock=lambda: TODAY)
    return TestClient(create_app(settings, engine))
