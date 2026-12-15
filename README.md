# Bilingual support bot

A customer support chatbot for an online clothing shop in Pakistan. It chats in
**English, Urdu (اردو) and Roman Urdu** ("mera order kab aayega?"), checks orders only
after the customer proves the order is theirs, answers policy questions from the shop's
own policy pages, prepares returns that the customer must confirm, and hands the chat to
a person when it should. It comes with an embeddable web chat widget, a support inbox
for human agents, tests, evals and CI.

The shop, Rang Bazaar, is fictional, and so are its orders and customers.

**Live demo:** https://vrda01-bilingual-support-bot.static.hf.space runs the bot's own Python
code in your browser with Pyodide, in demo mode, so it needs no server or API key. Its
build is in [deploy/huggingface](deploy/huggingface).

```
customer:  mera parcel abhi tak nahi aaya, order RB-10427 phone 0727
bot:       [Looking up your order] [Passing you to our team]
           Fatima, aap ka order RB-10427 late hai. Main ye hamari team ko de raha hoon
           taake woh TCS se pata karein. ...
```

## Why it's built this way

Most support chatbot demos are a prompt and a model. This one treats the model as the
part that understands people, and keeps every decision that matters in plain code:

| Problem | What the bot does |
|---|---|
| Roman Urdu and English share an alphabet | A small detector counts Roman Urdu and English function words, keeps the chat's language for short replies like "ok", and tells the model which language to answer in on every turn. |
| Anyone can type an order number | `lookup_order` needs the last 4 digits of the phone on the order. Wrong digits and unknown orders get the same answer, and lookups lock after 3 failures. |
| The model could approve a return by itself | `start_return` only creates a draft. `confirm_return` checks, on the server, that the customer's latest message is a clear yes ("yes", "haan", "جی ہاں") sent after the draft. |
| Return rules must be exact | The 7-day window, sale and final-sale items and order status are computed in `shop.py`, not judged by the model. |
| Customers paste card numbers and CNICs | They're removed (Luhn-checked) before anything is stored or sent to the model. |
| Policy search in three languages | BM25 over the policy pages, with a glossary that maps Urdu and Roman Urdu words onto the English policy terms. |
| Some things need a person | Cancellations, address changes, exchanges, late parcels and complaints open a ticket in the support inbox, and later messages wait for the agent. |
| The model can decline or fail | Server-side refusal fallback is on. A refusal, an API error or too many tool rounds gets a short reply in the customer's language offering a person, and the saved transcript stays valid. |
| A customer closes the tab mid-reply | The model call in flight is cancelled, so it stops costing money, and the chat's lock is released for the next message. |

## Architecture

```mermaid
flowchart LR
    W[Chat widget<br/>widget.js] -- POST message, SSE reply --> API[FastAPI<br/>api.py]
    I[Support inbox<br/>agent.html] -- bearer token --> API
    API --> E[Engine<br/>engine.py]
    E --> L[Language detector]
    E --> R[Redaction]
    E -- streamed, cached --> M[Claude<br/>or offline demo model]
    E --> T[Tools<br/>tools.py]
    T --> P[Policy search<br/>BM25 + glossary]
    T --> S[Order book and rules<br/>shop.py]
    T --> DB[(SQLite<br/>store.py)]
    E --> DB
```

One customer message goes through the engine like this:

1. Remove card numbers, CNICs and one-time codes.
2. Pick the reply language from the message, or keep the chat's language if the message
   carries no signal.
3. Send the conversation to the model with the 5 tools. Text streams to the widget as it
   is written.
4. Run each tool the model calls, validate its input with pydantic first, and send the
   results back. Repeat until the model answers in text (at most 6 rounds).
5. Save the model transcript (append-only, so thinking blocks and the prompt cache stay
   valid) and the transcript people see.

## Try it

You don't need an API key to try it. The demo backend is a rule-based stand-in for the
model that calls the same tools through the same engine.

```bash
pip install -e ".[dev]"
make demo                 # SB_BACKEND=demo, inbox token "demo-token"
```

Open http://127.0.0.1:8000 for the shop with the chat widget and
http://127.0.0.1:8000/agent for the support inbox (token `demo-token`).

Demo orders to try:

| Order | Phone digits | What it shows |
|---|---|---|
| RB-10421 | 0121 | Delivered 3 days ago, returnable |
| RB-10422 | 0222 | On the way with Leopards |
| RB-10423 | 0323 | Still being packed, can be cancelled by an agent |
| RB-10424 | 0424 | Delivered 15 days ago, outside the return window |
| RB-10425 | 0525 | Has a sale item that can only be exchanged |
| RB-10427 | 0727 | Late parcel, goes to a person |

For real replies from Claude:

```bash
export ANTHROPIC_API_KEY=...      # or sign in with `ant auth login`
SB_BACKEND=anthropic SB_AGENT_TOKEN=change-me sbot serve
```

Or chat in the terminal: `sbot chat --backend demo`.

With Docker: `docker compose up --build`, then open http://localhost:8000.

### Embedding the widget on another site

```html
<link rel="stylesheet" href="https://your-bot-host/static/widget.css">
<script>window.RB_CHAT_API = "https://your-bot-host";</script>
<script src="https://your-bot-host/static/widget.js" defer></script>
```

and set `SB_ALLOWED_ORIGINS='["https://your-shop.example"]'` on the bot.

## Evals

`sbot eval all` runs three suites and fails if any is under its threshold in
`evals/thresholds.toml`. CI runs them offline on every push.

| Suite | What it checks | Offline result |
|---|---|---|
| Language | 90 hand-written messages, 30 per language, plus 12 short follow-ups that should keep the chat's language | 90/90 and 12/12 |
| Retrieval | 43 policy questions in three languages; is the right section in the top 3? | hit@3 1.00, MRR 0.95 |
| Conversations | 15 multi-turn scripts run through the real engine and tools | 15/15 with the demo model |

The conversation scripts check the tools called, the reply language, required and
forbidden text, and the end state. They cover order status in each language, wrong
digits and the lockout, a return that needs a yes, a return that stays a draft, sale and
out-of-window returns, policy answers, handoffs, a late parcel, a cancellation, a pasted
card number and a prompt-injection attempt.

The same scripts run against Claude with `sbot eval conversations --backend anthropic`
(or the manual "live eval" job in CI, which needs an `ANTHROPIC_API_KEY` secret). That
run costs a little money and its numbers are not in this README yet.

The language and retrieval sets are small and were written by the author, so they show
the approach works rather than measure it at scale.

## Tests

98 tests (`pytest -q`) cover the language detector, policy search, order rules,
redaction, every tool's guard rails, the engine's tool loop (including refusals, API
errors, the round limit, cut-off tool input, the refusal-fallback echo rules and a
customer leaving mid-reply), and the web API (streaming, agent auth, returns, rate
limits, and the limiter forgetting idle visitors). The model is replaced by a
scripted fake, so tests are fast and free.

## Configuration

Settings come from environment variables starting with `SB_` (see `.env.example`).

| Variable | Default | Meaning |
|---|---|---|
| `SB_BACKEND` | `anthropic` | `anthropic` or `demo` |
| `SB_MODEL` | `claude-sonnet-5-5` | Claude model |
| `SB_EFFORT` | `low` | `low`, `medium` or `high` |
| `SB_AGENT_TOKEN` | empty | Turns on the support inbox |
| `SB_ALLOWED_ORIGINS` | `[]` | Sites allowed to embed the widget |
| `SB_RATE_LIMIT_PER_MINUTE` | `20` | Messages per minute per address |
| `SB_DB_PATH` | `support_bot.db` | SQLite file |

## Project layout

```
src/support_bot/
  engine.py       the tool loop and conversation rules
  tools.py        tool schemas and the code behind them
  shop.py         orders, verification, delivery dates, return rules
  policies.py     policy pages and BM25 search with the Urdu glossary
  language.py     English / Urdu / Roman Urdu detection
  redact.py       card number, CNIC and one-time code removal
  llm.py          Claude backend (streaming, caching, refusal fallback)
  demo_model.py   offline rule-based backend
  store.py        SQLite storage
  api.py          FastAPI app
  static/         widget and inbox (plain JS, no build step)
  data/           policy pages and demo orders
evals/            eval data and thresholds
tests/
docs/design-notes.md
```

## Limits

- Rate limits and conversation locks are in memory, so run one process, or move them to
  Redis before scaling out.
- The demo backend quotes English policy text inside Urdu and Roman Urdu replies; Claude
  translates.
- The order book is a JSON file of fictional orders. A real shop would put an API behind
  `OrderBook`.

## License

MIT
