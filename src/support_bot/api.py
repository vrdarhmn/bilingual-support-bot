"""The web app: the customer chat API (with streamed replies), the agent inbox API,
and the static widget and inbox pages."""

from __future__ import annotations

import json
import secrets
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Callable
from importlib import resources
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .catalog import bag_summary, load_catalog
from .config import Settings, get_settings
from .demo_model import DemoBackend
from .engine import Engine
from .llm import AnthropicBackend, ModelBackend
from .policies import PolicySearch, load_sections
from .shop import load_orders, today
from .store import ReturnStatus, Store

GREETING = (
    "Hi! I'm Rang Bazaar's stylist. Tell me the occasion, who it's for and your budget, and "
    "I'll find pieces you'll love. I can also track an order or help with a return.\n"
    "Aap Urdu ya Roman Urdu mein bhi likh sakte hain.\n"
    "آپ اردو میں بھی لکھ سکتے ہیں۔"
)


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class AgentReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class RateLimiter:
    """A sliding one-minute window per client address. In memory, one process."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self.per_minute = per_minute
        self.clock = clock
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self._last_sweep = clock()

    def _sweep(self, now: float) -> None:
        """Forget clients with no hits in the last minute, so the table stays small."""
        self._last_sweep = now
        for key in [k for k, q in self.hits.items() if not q or now - q[-1] > 60]:
            del self.hits[key]

    def check(self, key: str) -> bool:
        now = self.clock()
        if now - self._last_sweep > 60:
            self._sweep(now)
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


def build_engine(settings: Settings, store: Store | None = None) -> Engine:
    backend: ModelBackend = (
        DemoBackend(delay=0.01) if settings.backend == "demo" else AnthropicBackend(settings)
    )
    return Engine(
        settings=settings,
        store=store or Store(str(settings.db_path)),
        orders=load_orders(today()),
        policies=PolicySearch(load_sections()),
        backend=backend,
    )


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = engine or build_engine(settings)
    store = engine.store
    limiter = RateLimiter(settings.rate_limit_per_minute)

    app = FastAPI(title=f"{settings.shop_name} support bot", version=__version__)
    app.state.engine = engine
    if settings.allowed_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.allowed_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next: Any) -> Any:
        # Browsers would otherwise keep an old widget.js after an update. With no-cache
        # they still keep the file but check it with the server first (a cheap 304).
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    static = resources.files("support_bot").joinpath("static")
    app.mount("/static", StaticFiles(directory=str(static)), name="static")

    def client_key(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def rate_limited(request: Request) -> None:
        if not limiter.check(client_key(request)):
            raise HTTPException(429, "Too many messages. Please wait a minute.")

    def require_agent(authorization: Annotated[str | None, Header()] = None) -> None:
        if not settings.agent_token:
            raise HTTPException(503, "The agent inbox is turned off. Set SB_AGENT_TOKEN.")
        given = (authorization or "").removeprefix("Bearer ").strip()
        if not secrets.compare_digest(given.encode(), settings.agent_token.encode()):
            raise HTTPException(401, "Wrong or missing agent token.")

    def conversation_or_404(conv_id: str) -> Any:
        conv = store.get_conversation(conv_id)
        if conv is None:
            raise HTTPException(404, "No such conversation.")
        return conv

    # pages -----------------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return static.joinpath("index.html").read_text("utf-8")

    @app.get("/agent", response_class=HTMLResponse)
    def agent_page() -> str:
        return static.joinpath("agent.html").read_text("utf-8")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok", "backend": settings.backend}

    # customer API --------------------------------------------------------------------

    @app.get("/api/products")
    def products() -> dict[str, Any]:
        return {"products": [{**p.card(), "category": p.category} for p in load_catalog()]}

    @app.get("/api/conversations/{conv_id}/bag")
    def bag(conv_id: str) -> dict[str, Any]:
        conversation_or_404(conv_id)
        return bag_summary(store.bag(conv_id))

    @app.post("/api/conversations", dependencies=[Depends(rate_limited)])
    def start_conversation() -> dict[str, Any]:
        conv_id = store.create_conversation()
        store.add_display(conv_id, "bot", GREETING)
        return {"id": conv_id, "messages": store.display_messages(conv_id)}

    @app.post("/api/conversations/{conv_id}/messages", dependencies=[Depends(rate_limited)])
    async def send_message(conv_id: str, body: MessageIn) -> StreamingResponse:
        conversation_or_404(conv_id)

        async def events() -> AsyncIterator[str]:
            async for event in engine.respond(conv_id, body.text):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/conversations/{conv_id}/messages")
    def poll_messages(conv_id: str, after: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
        conv = conversation_or_404(conv_id)
        return {"status": conv.status, "messages": store.display_messages(conv_id, after)}

    # agent API -----------------------------------------------------------------------

    agent = [Depends(require_agent)]

    @app.get("/api/agent/tickets", dependencies=agent)
    def list_tickets(status: str | None = None) -> list[dict[str, Any]]:
        return store.tickets(status)

    @app.get("/api/agent/conversations/{conv_id}", dependencies=agent)
    def transcript(conv_id: str) -> dict[str, Any]:
        conv = conversation_or_404(conv_id)
        return {
            "id": conv.id,
            "status": conv.status,
            "language": conv.language,
            "verified_orders": conv.verified_orders,
            "cost_usd": round(conv.cost_usd, 5),
            "ticket": store.ticket_for(conv_id),
            "messages": store.display_messages(conv_id),
        }

    @app.post("/api/agent/conversations/{conv_id}/reply", dependencies=agent)
    def agent_reply(conv_id: str, body: AgentReplyIn) -> dict[str, Any]:
        conv = conversation_or_404(conv_id)
        if conv.status == "closed":
            raise HTTPException(409, "This chat is closed.")
        msg_id = store.add_display(conv_id, "agent", body.text.strip())
        store.set_status(conv_id, "with_agent")
        store.set_ticket_status(conv_id, "claimed")
        return {"id": msg_id}

    @app.post("/api/agent/conversations/{conv_id}/return-to-bot", dependencies=agent)
    def return_to_bot(conv_id: str) -> dict[str, str]:
        conv = conversation_or_404(conv_id)
        if conv.status == "closed":
            raise HTTPException(409, "This chat is closed.")
        engine.agent_returned_to_bot(conv_id)
        store.set_ticket_status(conv_id, "closed")
        store.add_display(conv_id, "system", "The assistant is back in this chat.")
        return {"status": "bot"}

    @app.post("/api/agent/conversations/{conv_id}/close", dependencies=agent)
    def close(conv_id: str) -> dict[str, str]:
        conversation_or_404(conv_id)
        store.set_status(conv_id, "closed")
        store.set_ticket_status(conv_id, "closed")
        store.add_display(conv_id, "system", "This chat was closed by the support team.")
        return {"status": "closed"}

    @app.get("/api/agent/stats", dependencies=agent)
    def stats() -> dict[str, Any]:
        return store.stats()

    @app.get("/api/agent/returns", dependencies=agent)
    def list_returns(status: str | None = None) -> list[dict[str, Any]]:
        return store.returns(status)

    @app.post("/api/agent/returns/{return_id}/{decision}", dependencies=agent)
    def decide_return(return_id: str, decision: str) -> dict[str, str]:
        if decision not in ("approve", "reject"):
            raise HTTPException(404, "Use approve or reject.")
        ret = store.get_return(return_id)
        if ret is None:
            raise HTTPException(404, "No such return.")
        if ret["status"] != "pending":
            raise HTTPException(409, f"This return is {ret['status']}, not pending.")
        status: ReturnStatus = "approved" if decision == "approve" else "rejected"
        store.set_return_status(return_id, status)
        store.add_display(
            ret["conv_id"],
            "system",
            f"Return {return_id} was {status} by the support team."
            + (
                " A courier will collect the item within 2 working days."
                if status == "approved"
                else " A support agent will explain why in this chat."
            ),
        )
        return {"status": status}

    return app
