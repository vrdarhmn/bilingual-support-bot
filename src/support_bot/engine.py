"""The conversation engine: one customer message in, a stream of events out.

Per message it redacts sensitive numbers, picks the reply language, then runs the
tool loop: ask the model, run the tools it calls, send the results back, and repeat
until the model answers in text or the round limit is reached. Tool results are always
paired with their calls, and the model transcript is only ever appended to.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .config import Settings
from .language import Lang, choose_reply_language
from .llm import BackendError, ModelBackend, runnable_tool_calls, sanitize_for_echo
from .policies import PolicySearch
from .prompts import CANNED, system_prompt, turn_context
from .redact import redact
from .shop import OrderBook, today
from .store import Store
from .tools import TOOLS, ToolContext, run_tool

log = logging.getLogger(__name__)

Event = dict[str, Any]

TOOL_LABELS: dict[str, str] = {
    "search_policies": "Checking our policies",
    "lookup_order": "Looking up your order",
    "start_return": "Preparing your return",
    "confirm_return": "Submitting your return",
    "handoff_to_human": "Passing you to our team",
}


@dataclass
class Engine:
    settings: Settings
    store: Store
    orders: OrderBook
    policies: PolicySearch
    backend: ModelBackend
    clock: Callable[[], date] = today
    _locks: dict[str, asyncio.Lock] = field(default_factory=dict)
    _inflight: dict[str, asyncio.Task[Any]] = field(default_factory=dict)

    def _lock(self, conv_id: str) -> asyncio.Lock:
        return self._locks.setdefault(conv_id, asyncio.Lock())

    async def respond(self, conv_id: str, text: str) -> AsyncIterator[Event]:
        async with self._lock(conv_id):
            try:
                async for event in self._respond(conv_id, text):
                    yield event
            finally:
                # If the customer left mid-reply (the stream was closed early), stop the
                # model call instead of letting it run, and bill, in the background.
                task = self._inflight.pop(conv_id, None)
                if task is not None and not task.done():
                    task.cancel()

    async def _respond(self, conv_id: str, raw_text: str) -> AsyncIterator[Event]:
        conv = self.store.get_conversation(conv_id)
        if conv is None:
            yield {"type": "error", "message": "unknown conversation"}
            return
        previous = _as_lang(conv.language)
        text = raw_text.strip()
        if not text:
            yield {"type": "error", "message": "empty message"}
            return

        if conv.status == "closed":
            lang = choose_reply_language(text, previous)
            yield {"type": "text", "text": CANNED["closed"][lang]}
            yield {"type": "done", "language": lang, "status": "closed"}
            return

        if len(text) > self.settings.max_message_chars:
            lang = choose_reply_language(text[:300], previous)
            yield {"type": "text", "text": CANNED["too_long"][lang]}
            yield {"type": "done", "language": lang, "status": conv.status}
            return

        cleaned = redact(text)
        lang = choose_reply_language(cleaned.text, previous)
        self.store.set_language(conv_id, lang)
        self.store.add_display(conv_id, "customer", cleaned.text)
        if cleaned.kinds:
            yield {"type": "redacted", "kinds": list(cleaned.kinds)}
        count = self.store.count_customer_message(conv_id)

        if conv.status in ("waiting_agent", "with_agent"):
            if conv.status == "waiting_agent":
                note = CANNED["queued_for_agent"][lang]
                self.store.add_display(conv_id, "bot", note)
                yield {"type": "text", "text": note}
            yield {"type": "done", "language": lang, "status": conv.status}
            return

        if count > self.settings.max_customer_messages:
            self.store.open_ticket(conv_id, "other", "Long chat, passed over automatically.", lang)
            self.store.set_status(conv_id, "waiting_agent")
            note = CANNED["chat_limit"][lang]
            self.store.add_display(conv_id, "bot", note)
            yield {"type": "text", "text": note}
            yield {"type": "handoff"}
            yield {"type": "done", "language": lang, "status": "waiting_agent"}
            return

        async for event in self._run_model(conv_id, cleaned.text, cleaned.kinds, lang):
            yield event

    async def _run_model(
        self, conv_id: str, text: str, removed: tuple[str, ...], lang: Lang
    ) -> AsyncIterator[Event]:
        now = self.clock()
        history = self.store.api_messages(conv_id)
        user_msg: dict[str, Any] = {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "text", "text": turn_context(lang, now.isoformat(), removed)},
            ],
        }
        pending: list[dict[str, Any]] = [user_msg]  # not yet saved
        ctx = ToolContext(conv_id, self.store, self.orders, self.policies, self.settings, now)
        system = system_prompt(self.settings.shop_name)
        queue: asyncio.Queue[str] = asyncio.Queue()
        reply_parts: list[str] = []
        handed_off = False
        streamed_any = False
        failure: str | None = None

        async def on_text(delta: str) -> None:
            await queue.put(delta)

        for _round in range(self.settings.max_tool_rounds):
            task = asyncio.create_task(
                self.backend.run(
                    system=system, messages=history + pending, tools=TOOLS, on_text=on_text
                )
            )
            self._inflight[conv_id] = task
            round_text: list[str] = []
            while not task.done() or not queue.empty():
                try:
                    delta = await asyncio.wait_for(queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
                if not round_text and reply_parts:
                    yield {"type": "text", "text": "\n\n"}
                round_text.append(delta)
                streamed_any = True
                yield {"type": "text", "text": delta}
            try:
                result = task.result()
            except BackendError as exc:
                log.warning("model call failed: %s", exc)
                failure = "error"
                break

            self.store.add_usage(conv_id, result.usage)
            if result.stop_reason == "refusal":
                failure = "refusal"
                break

            content = sanitize_for_echo(result.content)
            calls = runnable_tool_calls(content)
            pending.append({"role": "assistant", "content": content})
            if round_text:
                reply_parts.append("".join(round_text))

            if not calls:
                break

            results: list[dict[str, Any]] = []
            for call in calls:
                if result.stop_reason != "tool_use":
                    results.append(_tool_result(call["id"], "input was cut off, try again", True))
                    continue
                yield {
                    "type": "tool",
                    "name": call["name"],
                    "label": TOOL_LABELS.get(call["name"], "Working on it"),
                }
                outcome = run_tool(call["name"], call.get("input"), ctx)
                results.append(_tool_result(call["id"], outcome.content, outcome.is_error))
                handed_off = handed_off or outcome.handoff
            pending.append({"role": "user", "content": results})
            self.store.append_api_messages(conv_id, pending)
            history, pending = history + pending, []
        else:
            failure = "error"  # ran out of rounds while the model still wanted tools

        if failure:
            if streamed_any:
                yield {"type": "reset"}
            canned = CANNED[failure][lang]
            reply_parts = [canned]
            pending.append({"role": "assistant", "content": [{"type": "text", "text": canned}]})
            yield {"type": "text", "text": canned}

        if pending:
            pending = _ensure_valid_tail(history, pending)
            self.store.append_api_messages(conv_id, pending)

        reply = "\n\n".join(p.strip() for p in reply_parts if p.strip())
        if not reply and handed_off:
            reply = CANNED["queued_for_agent"][lang]
            yield {"type": "text", "text": reply}
        if reply:
            self.store.add_display(conv_id, "bot", reply)
        if handed_off:
            self.store.add_display(conv_id, "system", "Passed to a person on the support team.")
            yield {"type": "handoff"}
        conv = self.store.get_conversation(conv_id)
        yield {
            "type": "done",
            "language": lang,
            "status": conv.status if conv else "bot",
            "cost_usd": round(conv.cost_usd, 5) if conv else 0.0,
        }

    def agent_returned_to_bot(self, conv_id: str) -> None:
        """Tell the model what the human agent said, so the bot can pick up from there."""
        shown = self.store.display_messages(conv_id)
        since = [m for m in shown if m["sender"] in ("agent", "customer")][-20:]
        note = json.dumps(
            [{"from": m["sender"], "text": m["text"]} for m in since], ensure_ascii=False
        )
        self.store.append_api_messages(
            conv_id,
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "<support_agent_handover>\nA human support agent handled "
                            "the chat and has passed it back to you. Recent messages:\n"
                            f"{note}\n</support_agent_handover>",
                        }
                    ],
                },
                {"role": "assistant", "content": [{"type": "text", "text": "Understood."}]},
            ],
        )
        self.store.set_status(conv_id, "bot")


def _as_lang(value: str | None) -> Lang | None:
    if value == "en":
        return "en"
    if value == "ur":
        return "ur"
    if value == "roman_ur":
        return "roman_ur"
    return None


def _tool_result(tool_use_id: str, content: str, is_error: bool) -> dict[str, Any]:
    block: dict[str, Any] = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block


def _ensure_valid_tail(
    history: list[dict[str, Any]], pending: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Never save an assistant message whose tool calls have no results.

    If a failure left an assistant turn with tool calls at the end of ``pending``
    followed by the canned reply, pair the calls with error results first.
    """
    out: list[dict[str, Any]] = []
    for i, msg in enumerate(pending):
        out.append(msg)
        if msg["role"] != "assistant":
            continue
        calls = [b for b in msg["content"] if b.get("type") == "tool_use"]
        nxt = pending[i + 1] if i + 1 < len(pending) else None
        answered = (
            nxt is not None
            and nxt["role"] == "user"
            and any(b.get("type") == "tool_result" for b in nxt["content"])
        )
        if calls and not answered:
            out.append(
                {
                    "role": "user",
                    "content": [_tool_result(c["id"], "not run", True) for c in calls],
                }
            )
    return out
