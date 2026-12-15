# Design notes

Short notes on the choices that shaped the bot, and what was ruled out.

## Rules in code, judgement in the model

The model decides what the customer wants and which tool to call. Everything with a
right answer lives in code: who may see an order (`OrderBook.verify`), whether a return
is allowed (`return_eligibility`), whether the customer agreed (`is_clear_yes` checked
against the stored transcript), and what a customer may see of an order
(`public_view`, which never includes the phone or address). A prompt can be talked
around; a function can't.

## Verification

An order is shown only after the customer gives its number and the last 4 digits of the
phone on it. Unknown orders and wrong digits return the same error, so the bot can't be
used to find which order numbers exist. Three failures lock lookups for the chat. Once
verified, the order can be looked up again in the same chat without the digits, so the
model doesn't have to keep them.

## Two-step returns

`start_return` creates a draft and returns the refund amount and method.
`confirm_return` only succeeds if the latest customer message was sent after the draft
and is a short, clear yes with no "no", "nahi" or "wait" in it. The model can't approve
a return by calling the tool twice in one turn, because no new customer message exists
yet.

## Language

Arabic script means Urdu. For Latin script, the detector counts Roman Urdu function words
("hai", "kya", "mujhe", "kab") against English ones and ignores shop words both languages
use ("order", "refund"). A message with no signal, or a short English reply like "ok" in
an Urdu chat, keeps the chat's language. The chosen language goes to the model in a
`<turn_context>` block inside the user turn, not in the system prompt, so the system
prompt stays identical and caches.

## The model transcript is append-only

Each request sends the stored transcript plus the new message. Nothing earlier is ever
edited, which keeps thinking blocks valid when they're passed back and keeps the prompt
cache warm. When something fails mid-turn, the engine adds error results for any
unanswered tool call and a short assistant reply, so the next request is still valid.

## Refusals and fallbacks

Requests use the server-side refusal fallback (`fallbacks="default"`). If a fallback
happens partway through a response, thinking and tool calls before the last `fallback`
block are dropped from what's sent back, and only tool calls after it are run. If every
model declines (`stop_reason == "refusal"`), the customer gets a short reply in their
language offering a person.

## Streaming and tool input

Replies stream to the widget over server-sent events. Tools use strict schemas and
eager input streaming, and every tool input is validated with pydantic before it runs,
because a streamed input can arrive incomplete. A tool call cut off by `max_tokens` is
answered with an error result instead of being run.

## Why SQLite and plain JavaScript

The bot should run anywhere with `pip install` or one container. SQLite in WAL mode is
plenty for one process. The widget is one script and one stylesheet with no build step,
so a shop can paste two tags into its site. All text is set with `textContent`, so
nothing a customer, the model or an agent writes can run as code in the page.

## Ruled out

- **Embeddings for policy search.** Seven short pages don't need them, and BM25 plus a
  glossary is easy to inspect and test in three languages.
- **Letting the model write the handoff decision into the reply.** A tool call is easier
  to check in evals and impossible to miss in the inbox.
- **Forced tool choice.** The current models reject forced `tool_choice`, and the prompt
  plus strict tools is enough.
