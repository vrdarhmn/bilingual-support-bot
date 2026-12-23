import json
from typing import Any

import pytest

from support_bot.llm import TurnResult
from support_bot.store import Store, Usage
from tests.conftest import collect, reply_text
from tests.fakes import ScriptedBackend, backend_error, text, tool


def assert_valid_transcript(messages: list[dict[str, Any]]) -> None:
    """Every tool call is answered in the next message, and roles never repeat."""
    for i, m in enumerate(messages):
        if i:
            assert m["role"] != messages[i - 1]["role"] or m["role"] == "user", i
        calls = [b["id"] for b in m["content"] if b.get("type") == "tool_use"]
        if m["role"] == "assistant" and calls:
            nxt = messages[i + 1]
            answered = [b["tool_use_id"] for b in nxt["content"] if b.get("type") == "tool_result"]
            assert sorted(answered) == sorted(calls)


async def test_tool_loop_runs_tools_and_streams_reply(make_engine, store: Store, conv: str) -> None:
    backend = ScriptedBackend(
        tool("lookup_order", {"order_id": "RB-10422", "phone_last4": "0222"}),
        text("Your order is with Leopards."),
    )
    events = await collect(make_engine(backend), conv, "where is RB-10422? digits 0222")
    assert [e["name"] for e in events if e["type"] == "tool"] == ["lookup_order"]
    assert reply_text(events) == "Your order is with Leopards."
    assert events[-1]["type"] == "done" and events[-1]["language"] == "en"
    history = store.api_messages(conv)
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant"]
    result = json.loads(history[2]["content"][0]["content"])
    assert result["order_id"] == "RB-10422"
    assert_valid_transcript(history)
    # the turn note tells the model which language to answer in
    assert "reply_language: English" in backend.calls[0][-1]["content"][1]["text"]


async def test_transcript_is_append_only_and_keeps_thinking(
    make_engine, store: Store, conv: str
) -> None:
    thinking = {"type": "thinking", "thinking": "", "signature": "sig-123"}
    first = TurnResult(content=[thinking, {"type": "text", "text": "Hi"}], stop_reason="end_turn")
    backend = ScriptedBackend(first, text("Again"))
    engine = make_engine(backend)
    await collect(engine, conv, "hello")
    await collect(engine, conv, "hello again")
    sent_second_time = backend.calls[1]
    assert sent_second_time[:2] == store.api_messages(conv)[:2]
    assert sent_second_time[1]["content"][0] == thinking


async def test_reply_language_follows_customer(make_engine, conv: str) -> None:
    backend = ScriptedBackend(text("a"), text("b"), text("c"))
    engine = make_engine(backend)
    assert (await collect(engine, conv, "mera order kab aayega"))[-1]["language"] == "roman_ur"
    assert (await collect(engine, conv, "ok"))[-1]["language"] == "roman_ur"
    assert (await collect(engine, conv, "میرا آرڈر"))[-1]["language"] == "ur"
    assert "Urdu in Urdu script" in backend.calls[2][-1]["content"][1]["text"]


async def test_refusal_gives_canned_reply_and_valid_history(
    make_engine, store: Store, conv: str
) -> None:
    refused = TurnResult(
        content=[{"type": "text", "text": "partial"}], stop_reason="refusal", usage=Usage()
    )
    events = await collect(make_engine(ScriptedBackend(refused)), conv, "something odd")
    kinds = [e["type"] for e in events]
    assert "reset" in kinds
    assert "person on our team" in reply_text(events)
    history = store.api_messages(conv)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert "partial" not in json.dumps(history)


async def test_api_error_after_a_tool_keeps_history_valid(
    make_engine, store: Store, conv: str
) -> None:
    backend = ScriptedBackend(tool("search_policies", {"query": "refund"}), backend_error())
    events = await collect(make_engine(backend), conv, "refund?")
    assert "trouble" in reply_text(events)
    history = store.api_messages(conv)
    assert_valid_transcript(history)
    assert history[-1]["role"] == "assistant"


async def test_round_limit(make_engine, store: Store, conv: str) -> None:
    loops = [tool("search_policies", {"query": "x"}, tid=f"t{i}") for i in range(3)]
    events = await collect(make_engine(ScriptedBackend(*loops), max_tool_rounds=3), conv, "hi")
    assert "trouble" in reply_text(events)
    assert_valid_transcript(store.api_messages(conv))


async def test_fallback_echo_runs_only_the_new_models_tools(
    make_engine, store: Store, conv: str
) -> None:
    mixed = TurnResult(
        content=[
            {"type": "thinking", "thinking": "", "signature": "a"},
            {
                "type": "tool_use",
                "id": "old",
                "name": "handoff_to_human",
                "input": {"reason": "other", "summary": "x"},
            },
            {
                "type": "fallback",
                "from": {"model": "a"},
                "to": {"model": "b"},
                "trigger": {"type": "refusal"},
            },
            {
                "type": "tool_use",
                "id": "new",
                "name": "search_policies",
                "input": {"query": "refund"},
            },
        ],
        stop_reason="tool_use",
    )
    events = await collect(make_engine(ScriptedBackend(mixed, text("ok"))), conv, "refund")
    assert [e["name"] for e in events if e["type"] == "tool"] == ["search_policies"]
    assert store.tickets() == []
    history = store.api_messages(conv)
    assert [b["type"] for b in history[1]["content"]] == ["fallback", "tool_use"]
    assert_valid_transcript(history)


async def test_cut_off_tool_input_is_not_run(make_engine, store: Store, conv: str) -> None:
    cut = TurnResult(
        content=[
            {
                "type": "tool_use",
                "id": "t",
                "name": "handoff_to_human",
                "input": {"reason": "other"},
            }
        ],
        stop_reason="max_tokens",
    )
    await collect(make_engine(ScriptedBackend(cut, text("sorry"))), conv, "hi")
    assert store.tickets() == []
    assert_valid_transcript(store.api_messages(conv))


async def test_handoff_then_messages_wait_for_agent(make_engine, store: Store, conv: str) -> None:
    backend = ScriptedBackend(
        tool("handoff_to_human", {"reason": "customer_asked", "summary": "wants a person"}),
        text("A person will reply here."),
    )
    engine = make_engine(backend)
    events = await collect(engine, conv, "person please")
    assert any(e["type"] == "handoff" for e in events)
    events = await collect(engine, conv, "hello?")
    assert "person from our team" in reply_text(events)
    assert len(backend.calls) == 2  # the model wasn't called for the queued message
    engine.agent_returned_to_bot(conv)
    assert store.get_conversation(conv).status == "bot"  # type: ignore[union-attr]
    assert_valid_transcript(store.api_messages(conv))


async def test_redacted_text_never_reaches_model_or_storage(
    make_engine, store: Store, conv: str
) -> None:
    backend = ScriptedBackend(text("noted"))
    events = await collect(make_engine(backend), conv, "card 4242 4242 4242 4242")
    assert events[0] == {"type": "redacted", "kinds": ["card number"]}
    sent = json.dumps(backend.calls)
    stored = json.dumps(store.api_messages(conv)) + json.dumps(store.display_messages(conv))
    assert "4242 4242" not in sent and "4242 4242" not in stored
    assert "removed_from_message: card number" in sent


async def test_limits(make_engine, store: Store, conv: str) -> None:
    engine = make_engine(ScriptedBackend(text("a")), max_message_chars=20, max_customer_messages=1)
    events = await collect(engine, conv, "x" * 50)
    assert "shorter" in reply_text(events)
    await collect(engine, conv, "hi")
    events = await collect(engine, conv, "hi again")
    assert "passed it to a person" in reply_text(events)
    assert store.get_conversation(conv).status == "waiting_agent"  # type: ignore[union-attr]


async def test_long_chat_handed_back_reaches_the_bot_again(
    make_engine, store: Store, conv: str
) -> None:
    backend = ScriptedBackend(text("a"), text("back again"))
    engine = make_engine(backend, max_customer_messages=1)
    await collect(engine, conv, "hi")
    await collect(engine, conv, "hi again")  # over the limit: handed to a person
    engine.agent_returned_to_bot(conv)
    events = await collect(engine, conv, "thanks, one more question")
    assert "back again" in reply_text(events)
    assert store.get_conversation(conv).status == "bot"  # type: ignore[union-attr]


async def test_closed_chat(make_engine, store: Store, conv: str) -> None:
    store.set_status(conv, "closed")
    events = await collect(make_engine(ScriptedBackend()), conv, "hi")
    assert "closed" in reply_text(events)


async def test_usage_is_recorded(make_engine, store: Store, conv: str) -> None:
    await collect(make_engine(ScriptedBackend(text("hi"))), conv, "hello")
    assert store.usage(conv).input_tokens == 100
    assert store.get_conversation(conv).cost_usd > 0  # type: ignore[union-attr]


class _SlowBackend:
    """Streams one word, then waits on the model forever, like a long reply in flight."""

    def __init__(self) -> None:
        self.cancelled = False

    async def run(self, *, system: str, messages: Any, tools: Any, on_text: Any) -> TurnResult:
        import asyncio

        await on_text("Checking")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        raise AssertionError("unreachable")


async def test_model_call_is_cancelled_when_the_customer_leaves(
    make_engine, store: Store, conv: str
) -> None:
    import asyncio

    backend = _SlowBackend()
    engine = make_engine(backend)
    stream = engine.respond(conv, "where is my order?")
    async for ev in stream:
        if ev["type"] == "text":
            break
    await stream.aclose()  # the browser closed the tab mid-reply
    await asyncio.sleep(0.05)
    assert backend.cancelled, "the model call kept running (and billing) after the customer left"
    # the next message is not blocked behind the abandoned one
    assert not engine._lock(conv).locked()


async def test_demo_model_takes_the_phone_digits_on_their_own(
    make_engine, store: Store, conv: str
) -> None:
    from support_bot.demo_model import DemoBackend

    engine = make_engine(DemoBackend())
    await collect(engine, conv, "Mera order kahan hai?")
    events = await collect(engine, conv, "1874")  # digits but no order number yet
    assert "order number" in reply_text(events)
    await collect(engine, conv, "RB-10422")
    events = await collect(engine, conv, "0222")
    assert "RB-10422" in reply_text(events)
    assert store.get_conversation(conv).verified_orders == ["RB-10422"]  # type: ignore[union-attr]


# Questions customers asked in testing, and a phrase the demo model's answer must contain.
DEMO_ANSWERS = [
    ("Is cash on delivery available for a Rs 30,000 order?", "Rs 25,000"),
    ("will my parcel come on sunday?", "Sundays"),
    ("return kitne din mein kar sakte hain?", "7 days"),
    ("Do you ship to London?", "Pakistan"),
    ("My payment was deducted but the order failed", "3 working days"),
    ("hi", "what are you looking for"),
    ("helo how are u?", "doing well"),
    ("are you a bot?", "chatbot"),
    ("salam bhai", "wa alaikum assalam"),
    ("thanks!", "welcome"),
    ("What can you do?", "order"),
    ("Where is my order?", "order number"),
    # Not in the policies: say so, never quote a section that answers something else.
    ("give me reviews of your clents and tmhara best selling products konsa hai?", "best sellers"),
    ("What are your best sellers?", "best sellers"),
    ("How much does the khaddar kurta cost?", "Rs 3,990"),
    ("How much is the delivery charge?", "Rs 250"),
]


@pytest.mark.parametrize(("question", "phrase"), DEMO_ANSWERS)
async def test_demo_model_answers_in_context(
    make_engine, store: Store, question: str, phrase: str
) -> None:
    from support_bot.demo_model import DemoBackend

    engine = make_engine(DemoBackend())
    events = await collect(engine, store.create_conversation(), question)
    assert phrase.lower() in reply_text(events).lower()


async def test_demo_model_takes_a_whole_phone_number(make_engine, store: Store, conv: str) -> None:
    from support_bot.demo_model import DemoBackend

    engine = make_engine(DemoBackend())
    await collect(engine, conv, "Where is my order RB-10422?")
    events = await collect(engine, conv, "my number is 0300-0000222")
    assert store.get_conversation(conv).verified_orders == ["RB-10422"]  # type: ignore[union-attr]
    assert "0300" not in json.dumps(events)  # only the last 4 digits ever reach the tool


async def test_demo_model_keeps_the_draft_when_the_customer_says_no(
    make_engine, store: Store, conv: str
) -> None:
    from support_bot.demo_model import DemoBackend

    engine = make_engine(DemoBackend())
    await collect(engine, conv, "I want to return order RB-10421, phone 0111")
    events = await collect(engine, conv, "no wait")
    assert not any(
        e.get("type") == "tool_result" and e.get("name") == "confirm_return" for e in events
    )


# Follow-ups that only make sense with the question before them, and vague messages the
# bot should answer with a question of its own. The last reply must contain the phrase.
DEMO_CHATS = [
    (["How long does delivery take to Lahore?", "what about Multan?"], "4 to 7"),
    (["How do I wash lawn?", "and khaddar?"], "by hand"),
    (["Is delivery free?", "and if my order is Rs 2,000?"], "Rs 250"),
    (["What are your support hours?", "do you work on Sunday?"], "Monday to Saturday"),
    (["What is your return policy?", "and when do I get my money back?"], "5 to 7"),
    (["How do I get a refund for a cash on delivery order?", "how long will it take?"], "5 to 7"),
    (["What payment methods do you accept?", "is Easypaisa ok?"], "Easypaisa"),
    (["Do you have shops in Lahore?", "kahin bhi nahi?"], "physical stores"),
    (["delivery", "how much does it cost?"], "Rs 250"),
    (["I have a problem"], "What's the problem?"),
    (["return"], "start a return"),
    (["payment issue"], "went wrong?"),
    (["mujhe masla hai"], "Masla kya hai?"),
]


@pytest.mark.parametrize(("messages", "phrase"), DEMO_CHATS)
async def test_demo_model_answers_follow_ups_in_context(
    make_engine, store: Store, messages: list[str], phrase: str
) -> None:
    from support_bot.demo_model import DemoBackend

    engine = make_engine(DemoBackend())
    conv = store.create_conversation()
    for message in messages:
        events = await collect(engine, conv, message)
    assert phrase.lower() in reply_text(events).lower()
