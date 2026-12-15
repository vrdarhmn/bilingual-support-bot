"""Talking to the model: one streamed request per step of the tool loop.

The engine depends on the small ``ModelBackend`` protocol, not on the SDK, so the same
loop runs against Claude, the offline demo model, and scripted fakes in tests.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from .config import Settings
from .store import Usage

OnText = Callable[[str], Awaitable[None]]


@dataclass
class TurnResult:
    """One model response, as plain dicts ready to store and send back next time."""

    content: list[dict[str, Any]]
    stop_reason: str | None
    usage: Usage = field(default_factory=Usage)
    model: str = ""


class ModelBackend(Protocol):
    async def run(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText,
    ) -> TurnResult: ...


class BackendError(Exception):
    """The model could not be reached or returned something unusable."""


def estimate_cost(usage: Usage, settings: Settings) -> float:
    per_m = 1_000_000
    return round(
        usage.input_tokens * settings.price_input_per_mtok / per_m
        + usage.output_tokens * settings.price_output_per_mtok / per_m
        + usage.cache_read_tokens * settings.price_cache_read_per_mtok / per_m
        + usage.cache_write_tokens * settings.price_cache_write_per_mtok / per_m,
        6,
    )


_DROP_BEFORE_FALLBACK = {"thinking", "redacted_thinking", "tool_use"}


def sanitize_for_echo(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prepare a response's blocks to be sent back on the next request.

    After a mid-response fallback, the declining model's thinking and unfinished tool
    calls (everything of those kinds before the last ``fallback`` block) are dropped.
    The fallback block itself stays where it is. Everything else is kept unchanged,
    because thinking blocks must be passed back exactly as received.
    """
    last = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    if last < 0:
        return content
    return [
        b
        for i, b in enumerate(content)
        if not (i < last and b.get("type") in _DROP_BEFORE_FALLBACK)
    ]


def runnable_tool_calls(content: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Tool calls the engine may execute: only those after the last fallback block."""
    last = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    return [b for i, b in enumerate(content) if i > last and b.get("type") == "tool_use"]


class AnthropicBackend:
    """Claude through the official SDK, streamed, with prompt caching and the
    server-side refusal fallback turned on."""

    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        from anthropic import AsyncAnthropic

        self.settings = settings
        self.client = client if client is not None else AsyncAnthropic()

    async def run(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText,
    ) -> TurnResult:
        import anthropic

        s = self.settings
        kwargs: dict[str, Any] = {
            "model": s.model,
            "max_tokens": s.max_tokens,
            "system": system,
            "messages": messages,
            "tools": tools,
            "tool_choice": {"type": "auto"},
            "output_config": {"effort": s.effort},
        }
        if s.prompt_caching:
            kwargs["cache_control"] = {"type": "ephemeral"}
        if s.refusal_fallback:
            kwargs["betas"] = ["server-side-fallback-2026-07-01"]
            kwargs["fallbacks"] = "default"
        try:
            async with self.client.beta.messages.stream(**kwargs) as stream:
                async for text in stream.text_stream:
                    await on_text(text)
                message = await stream.get_final_message()
        except anthropic.APIError as exc:
            raise BackendError(f"{type(exc).__name__}: {exc}") from exc
        except ValueError as exc:  # a streamed tool input that never became valid JSON
            raise BackendError(f"bad streamed tool input: {exc}") from exc

        u = message.usage
        usage = Usage(
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=u.cache_read_input_tokens or 0,
            cache_write_tokens=u.cache_creation_input_tokens or 0,
        )
        usage.cost_usd = estimate_cost(usage, s)
        return TurnResult(
            content=[
                b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in message.content
            ],
            stop_reason=message.stop_reason,
            usage=usage,
            model=message.model,
        )
