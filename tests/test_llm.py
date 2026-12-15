from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import pytest

from support_bot.config import Settings
from support_bot.llm import (
    AnthropicBackend,
    BackendError,
    estimate_cost,
    runnable_tool_calls,
    sanitize_for_echo,
)
from support_bot.store import Usage

FALLBACK = {
    "type": "fallback",
    "from": {"model": "a"},
    "to": {"model": "b"},
    "trigger": {"type": "refusal"},
}


def test_sanitize_drops_declined_work_before_fallback() -> None:
    content = [
        {"type": "thinking", "thinking": "", "signature": "s1"},
        {"type": "text", "text": "Let me check"},
        {"type": "tool_use", "id": "t1", "name": "lookup_order", "input": {}},
        FALLBACK,
        {"type": "thinking", "thinking": "", "signature": "s2"},
        {"type": "tool_use", "id": "t2", "name": "lookup_order", "input": {}},
    ]
    out = sanitize_for_echo(content)
    assert [b["type"] for b in out] == ["text", "fallback", "thinking", "tool_use"]
    assert out[2]["signature"] == "s2"
    assert [c["id"] for c in runnable_tool_calls(content)] == ["t2"]


def test_sanitize_leaves_normal_responses_alone() -> None:
    content = [
        {"type": "thinking", "thinking": "", "signature": "s"},
        {"type": "tool_use", "id": "t", "name": "x", "input": {}},
    ]
    assert sanitize_for_echo(content) is content
    assert len(runnable_tool_calls(content)) == 1


def test_cost_estimate() -> None:
    s = Settings()
    usage = Usage(input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=1_000_000)
    assert estimate_cost(usage, s) == pytest.approx(2.0 + 1.0 + 0.1)


class FakeStream:
    def __init__(self, message: Any, texts: list[str]) -> None:
        self.message = message
        self.texts = texts

    async def __aenter__(self) -> "FakeStream":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    @property
    def text_stream(self):  # type: ignore[no-untyped-def]
        async def gen():  # type: ignore[no-untyped-def]
            for t in self.texts:
                yield t

        return gen()

    async def get_final_message(self) -> Any:
        return self.message


class FakeClient:
    def __init__(self, message: Any = None, error: Exception | None = None) -> None:
        self.kwargs: dict[str, Any] = {}
        self.error = error
        self.message = message
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs: Any) -> FakeStream:
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return FakeStream(self.message, ["Hel", "lo"])


def _message() -> Any:
    block = SimpleNamespace(model_dump=lambda **kw: {"type": "text", "text": "Hello"})
    usage = SimpleNamespace(
        input_tokens=10,
        output_tokens=5,
        cache_read_input_tokens=100,
        cache_creation_input_tokens=None,
    )
    return SimpleNamespace(content=[block], stop_reason="end_turn", usage=usage, model="m")


async def test_backend_sends_fallback_caching_and_effort() -> None:
    client = FakeClient(_message())
    backend = AnthropicBackend(Settings(), client=client)
    seen: list[str] = []

    async def on_text(t: str) -> None:
        seen.append(t)

    result = await backend.run(system="s", messages=[], tools=[], on_text=on_text)
    kw = client.kwargs
    assert kw["fallbacks"] == "default"
    assert kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert kw["cache_control"] == {"type": "ephemeral"}
    assert kw["output_config"] == {"effort": "low"}
    assert kw["tool_choice"] == {"type": "auto"}
    assert "temperature" not in kw and "thinking" not in kw
    assert "".join(seen) == "Hello"
    assert result.content == [{"type": "text", "text": "Hello"}]
    assert result.usage.cache_read_tokens == 100 and result.usage.cost_usd > 0


async def test_backend_settings_can_turn_features_off() -> None:
    client = FakeClient(_message())
    s = Settings(refusal_fallback=False, prompt_caching=False)

    async def on_text(t: str) -> None: ...

    await AnthropicBackend(s, client=client).run(system="s", messages=[], tools=[], on_text=on_text)
    assert "fallbacks" not in client.kwargs and "cache_control" not in client.kwargs


async def test_api_errors_become_backend_errors() -> None:
    req = httpx.Request("POST", "https://example.invalid")
    client = FakeClient(error=anthropic.APIConnectionError(request=req))

    async def on_text(t: str) -> None: ...

    with pytest.raises(BackendError):
        await AnthropicBackend(Settings(), client=client).run(
            system="s", messages=[], tools=[], on_text=on_text
        )
