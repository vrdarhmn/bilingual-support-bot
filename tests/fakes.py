"""A scripted stand-in for the model, for tests."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from support_bot.llm import BackendError, OnText, TurnResult
from support_bot.store import Usage

Step = TurnResult | Exception | Callable[[list[dict[str, Any]]], TurnResult]


def text(t: str, stop: str = "end_turn") -> TurnResult:
    return TurnResult(
        content=[{"type": "text", "text": t}],
        stop_reason=stop,
        usage=Usage(input_tokens=100, output_tokens=20, cost_usd=0.0004),
    )


def tool(name: str, args: dict[str, Any], tid: str = "toolu_1", before: str = "") -> TurnResult:
    content: list[dict[str, Any]] = []
    if before:
        content.append({"type": "text", "text": before})
    content.append({"type": "tool_use", "id": tid, "name": name, "input": args})
    return TurnResult(content=content, stop_reason="tool_use", usage=Usage(cost_usd=0.0001))


class ScriptedBackend:
    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.calls: list[list[dict[str, Any]]] = []
        self.systems: list[str] = []

    async def run(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_text: OnText,
    ) -> TurnResult:
        self.calls.append(copy.deepcopy(messages))
        self.systems.append(system)
        if not self.steps:
            raise AssertionError("the model was called more times than scripted")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        result = step(messages) if callable(step) else step
        for block in result.content:
            if block["type"] == "text":
                await on_text(block["text"])
        return result


def backend_error() -> BackendError:
    return BackendError("APIConnectionError: boom")
