# Bilingual support bot

A shopping stylist and support chatbot for an online clothing shop in Pakistan. It chats
in **English, Urdu (اردو) and Roman Urdu** ("mehndi ke liye kuch peela chahiye, 6k tak").
Tell it the occasion, who it's for and a budget, and it suggests pieces from the shop's
catalogue as product cards, narrows them down ("something cheaper", "in green?"),
compares two, and fills a bag, checking sizes and stock. It also checks orders only after
the customer proves the order is theirs, answers policy questions from the shop's own
policy pages, prepares returns that the customer must confirm, and hands the chat to a
person when it should. It comes with an embeddable web chat widget with voice input, a
support inbox for human agents, tests, evals and CI.

The shop, Rang Bazaar, is fictional, and so are its orders and customers.

**Live demo:** https://vrda01-bilingual-support-bot.static.hf.space runs the bot's own Python
code in your browser with Pyodide, in demo mode, so it needs no server or API key. Its
build is in [deploy/huggingface](deploy/huggingface).

```
customer:  I need a mehndi outfit under Rs 6,000
bot:       [Finding pieces for you]
           Here are 3 picks for a mehndi under Rs 6,000. Tap a size to add one to your bag.
           [Phulkari dupatta Rs 3,290] [Chiffon dupatta, rose Rs 1,290] [Cotton kurta, mustard Rs 1,490]
customer:  doosra wala le lo
bot:       Added Chiffon dupatta, rose to your bag. Your total is Rs 1,290 (Rs 1,540 with
           delivery). Add Rs 1,710 more for free delivery.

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
| The model could invent products or prices | `search_products` reads the 24-piece catalogue (`data/products.json`) and understands occasions, colours, budgets, sizes and who it's for in all three languages. The chat draws product cards from the tool result itself, so the prices and stock the customer sees always come from the catalogue. |
| A bag needs real rules | `add_to_bag` refuses a missing or sold-out size and lists the sizes in stock; the bag's subtotal, delivery charge, free-delivery gap and cash-on-delivery limit are computed in `catalog.py`. |
| "How do I wash the khaddar shawl?" names a product | It's still a care question: a question about the shop's rules goes to policy search, and only a shopping request goes to the stylist. |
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
    T --> C[Catalogue and bag<br/>catalog.py]
    T --> S[Order book and rules<br/>shop.py]
    T --> DB[(SQLite<br/>store.py)]
    E --> DB
```

One customer message goes through the engine like this:

1. Remove card numbers, CNICs and one-time codes.
2. Pick the reply language from the message, or keep the chat's language if the message
   carries no signal.
3. Send the conversation to the model with the 9 tools. Text streams to the widget as it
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

On Windows PowerShell, `make` isn't available, so start it like this:

```powershell
pip install -e ".[dev]"
$env:SB_BACKEND = "demo"; $env:SB_AGENT_TOKEN = "demo-token"; sbot serve
```

Open http://127.0.0.1:8000 for the shop with the chat widget and
http://127.0.0.1:8000/agent for the support inbox (token `demo-token`).

### Seeing what the AI does

- **AI steps in the chat.** With the *Show AI steps* switch on (the demo shop turns it
  on), each customer message gets a card showing the reply language and the evidence
  for it, anything that was removed, and every tool the model called with its outcome,
  for example `lookup_order: verified RB-10422, status dispatched`. The engine streams
  these as `analysis` and `tool_result` events; they never include phone digits.
- **Shopping with the stylist.** Ask from the box at the top of the shop page or in the
  chat: "Eid gift for my mother under Rs 5,000", "something warm for Murree", "shaadi ke
  liye kurta, size M". Suggestions arrive as product cards; tap a size to add one to the
  bag, or say "something cheaper", "show more", "in green?", "compare the first two",
  "add the second one" or "what's in my bag?". The shop's own *Add to bag* buttons go
  through the stylist too, so it asks for a size when one is needed, and the bag count in
  the header follows the chat's bag.
- **Voice input.** In Chrome and Edge the chat has a microphone, with a switch between
  English and Urdu (`ur-PK`) recognition. What it hears goes into the message box to
  check before sending.
- **One-click scenarios.** The *Try the stylist* section of the shop sends a
  ready-made conversation: finding an outfit, narrowing it down, comparing, shopping in
  Roman Urdu, a late parcel, a policy question in Urdu, a return, someone else's order,
  a pasted card number.
- **Insights in the inbox.** The *Insights* page (from `GET /api/agent/stats`) counts
  chats, verified orders, handovers and failed order checks, and charts reply
  languages, tool calls, handover reasons and returns.
- **New chat** in the widget starts over without clearing the browser's storage.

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

and set `SB_ALLOWED_ORIGINS='["https://your-shop.example"]'` on the bot. Add
`<script>window.RB_SHOW_STEPS = true;</script>` before the widget to show the AI steps
by default.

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

485 tests (`pytest -q`) cover the language detector, everyday chat (shorthand like
"helo how r u", typos, small talk, off-topic requests, frustration), policy search, order rules,
redaction, the catalogue and the stylist (reading wishes in three languages, budgets,
sizes, stock and the bag), every tool's guard rails, the engine's tool loop (including refusals, API
errors, the round limit, cut-off tool input, the refusal-fallback echo rules and a
customer leaving mid-reply), and the web API (streaming, agent auth, returns, rate
limits, and the limiter forgetting idle visitors). The model is replaced by a
scripted fake, so tests are fast and free.

`tests/test_question_bank.py` puts 262 customer chats to the offline demo model, in
English, Urdu and Roman Urdu, with typos, follow-ups ("and khaddar?"), vague messages
("I have a problem"), shopping requests ("Ammi ke liye Eid ka tohfa, 5000 tak") and
questions nobody can answer. Each reply must quote the right policy section, show
product cards or the bag, ask a clarifying question, ask for the order details, hand over
to a person, or say it doesn't know, whichever the case allows.
Quoting a wrong section always fails: a wrong answer is worse than "I don't know". The
last 100 chats were written blind, before any rule was changed for them: the first set
scored 43/60 on its first run and the second 31/40, and both now pass.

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
| `SB_FORWARDED_ALLOW_IPS` | empty | Proxy addresses to trust for `X-Forwarded-For`; set it behind a load balancer, or every customer shares one rate limit |
| `SB_DB_PATH` | `support_bot.db` | SQLite file |

## Project layout

```
src/support_bot/
  engine.py       the tool loop and conversation rules
  tools.py        tool schemas and the code behind them
  shop.py         orders, verification, delivery dates, return rules
  policies.py     policy pages and BM25 search with the Urdu glossary
  catalog.py      products, reading what a customer wants, search, the bag
  language.py     English / Urdu / Roman Urdu detection
  redact.py       card number, CNIC and one-time code removal
  llm.py          Claude backend (streaming, caching, refusal fallback)
  demo_model.py   offline rule-based backend
  demo_stylist.py the offline backend's shopping rules and replies
  demo_chat.py    the offline backend's chat-speak reading and small talk
  store.py        SQLite storage
  api.py          FastAPI app
  static/         widget and inbox (plain JS, no build step)
  data/           policy pages, demo orders and the product catalogue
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
