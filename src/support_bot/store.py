"""SQLite storage for conversations, the model transcript, tickets and return requests.

Two transcripts are kept per conversation:

* ``api_messages`` is the exact message list sent to the model. It is append-only,
  because thinking blocks must be passed back unchanged and prompt caching needs a
  stable prefix.
* ``display_messages`` is what people see: the customer, the bot, a human agent and
  system notes. The widget and the agent inbox poll it.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

ConvStatus = Literal["bot", "waiting_agent", "with_agent", "closed"]
# "cards" holds the JSON of product or bag cards the stylist showed, to draw them again.
Sender = Literal["customer", "bot", "agent", "system", "cards"]
ReturnStatus = Literal["draft", "pending", "approved", "rejected", "cancelled"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'bot',
    language TEXT,
    verified_orders TEXT NOT NULL DEFAULT '[]',
    failed_verifications INTEGER NOT NULL DEFAULT 0,
    customer_messages INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cache_read_tokens INTEGER NOT NULL DEFAULT 0,
    cache_write_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS api_messages (
    conv_id TEXT NOT NULL REFERENCES conversations(id),
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    PRIMARY KEY (conv_id, seq)
);
CREATE TABLE IF NOT EXISTS display_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL REFERENCES conversations(id),
    sender TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS display_by_conv ON display_messages(conv_id, id);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id TEXT NOT NULL REFERENCES conversations(id),
    reason TEXT NOT NULL,
    summary TEXT NOT NULL,
    language TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bag_items (
    conv_id TEXT NOT NULL REFERENCES conversations(id),
    product_id TEXT NOT NULL,
    size TEXT NOT NULL,
    qty INTEGER NOT NULL,
    PRIMARY KEY (conv_id, product_id, size)
);
CREATE TABLE IF NOT EXISTS returns (
    id TEXT PRIMARY KEY,
    conv_id TEXT NOT NULL REFERENCES conversations(id),
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    created_after_message INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Conversation:
    id: str
    status: ConvStatus
    language: str | None
    verified_orders: list[str]
    failed_verifications: int
    customer_messages: int
    cost_usd: float


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._db.execute("PRAGMA journal_mode = WAL")
        self._lock = threading.RLock()
        with self._tx() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._db
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def close(self) -> None:
        self._db.close()

    # conversations -----------------------------------------------------------------

    def create_conversation(self) -> str:
        conv_id = "c_" + secrets.token_urlsafe(16)
        ts = now_iso()
        with self._tx() as db:
            db.execute(
                "INSERT INTO conversations (id, created_at, updated_at) VALUES (?, ?, ?)",
                (conv_id, ts, ts),
            )
        return conv_id

    def get_conversation(self, conv_id: str) -> Conversation | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM conversations WHERE id = ?", (conv_id,)
            ).fetchone()
        if row is None:
            return None
        return Conversation(
            id=row["id"],
            status=row["status"],
            language=row["language"],
            verified_orders=json.loads(row["verified_orders"]),
            failed_verifications=row["failed_verifications"],
            customer_messages=row["customer_messages"],
            cost_usd=row["cost_usd"],
        )

    def _update(self, conv_id: str, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._tx() as db:
            db.execute(
                f"UPDATE conversations SET {cols}, updated_at = ? WHERE id = ?",
                (*fields.values(), now_iso(), conv_id),
            )

    def set_status(self, conv_id: str, status: ConvStatus) -> None:
        self._update(conv_id, status=status)

    def set_language(self, conv_id: str, language: str) -> None:
        self._update(conv_id, language=language)

    def add_verified_order(self, conv_id: str, order_id: str) -> None:
        conv = self.get_conversation(conv_id)
        if conv and order_id not in conv.verified_orders:
            self._update(conv_id, verified_orders=json.dumps([*conv.verified_orders, order_id]))

    def add_failed_verification(self, conv_id: str) -> int:
        with self._tx() as db:
            db.execute(
                "UPDATE conversations SET failed_verifications = failed_verifications + 1 "
                "WHERE id = ?",
                (conv_id,),
            )
            row = db.execute(
                "SELECT failed_verifications FROM conversations WHERE id = ?", (conv_id,)
            ).fetchone()
        return int(row[0])

    def count_customer_message(self, conv_id: str) -> int:
        with self._tx() as db:
            db.execute(
                "UPDATE conversations SET customer_messages = customer_messages + 1 WHERE id = ?",
                (conv_id,),
            )
            row = db.execute(
                "SELECT customer_messages FROM conversations WHERE id = ?", (conv_id,)
            ).fetchone()
        return int(row[0])

    def reset_customer_messages(self, conv_id: str) -> None:
        self._update(conv_id, customer_messages=0)

    def add_usage(self, conv_id: str, usage: Usage) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE conversations SET input_tokens = input_tokens + ?, "
                "output_tokens = output_tokens + ?, cache_read_tokens = cache_read_tokens + ?, "
                "cache_write_tokens = cache_write_tokens + ?, cost_usd = cost_usd + ? "
                "WHERE id = ?",
                (
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.cache_read_tokens,
                    usage.cache_write_tokens,
                    usage.cost_usd,
                    conv_id,
                ),
            )

    def usage(self, conv_id: str) -> Usage:
        with self._lock:
            row = self._db.execute(
                "SELECT input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
                "cost_usd FROM conversations WHERE id = ?",
                (conv_id,),
            ).fetchone()
        return Usage(*row) if row else Usage()

    # model transcript --------------------------------------------------------------

    def api_messages(self, conv_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT role, content FROM api_messages WHERE conv_id = ? ORDER BY seq",
                (conv_id,),
            ).fetchall()
        return [{"role": r["role"], "content": json.loads(r["content"])} for r in rows]

    def append_api_messages(self, conv_id: str, messages: list[dict[str, Any]]) -> None:
        with self._tx() as db:
            row = db.execute(
                "SELECT COALESCE(MAX(seq), -1) FROM api_messages WHERE conv_id = ?", (conv_id,)
            ).fetchone()
            seq = int(row[0]) + 1
            for i, m in enumerate(messages):
                db.execute(
                    "INSERT INTO api_messages (conv_id, seq, role, content) VALUES (?, ?, ?, ?)",
                    (conv_id, seq + i, m["role"], json.dumps(m["content"], ensure_ascii=False)),
                )

    # what people see ---------------------------------------------------------------

    def add_display(self, conv_id: str, sender: Sender, text: str) -> int:
        with self._tx() as db:
            cur = db.execute(
                "INSERT INTO display_messages (conv_id, sender, text, created_at) "
                "VALUES (?, ?, ?, ?)",
                (conv_id, sender, text, now_iso()),
            )
            return int(cur.lastrowid or 0)

    def display_messages(self, conv_id: str, after: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, sender, text, created_at FROM display_messages "
                "WHERE conv_id = ? AND id > ? ORDER BY id",
                (conv_id, after),
            ).fetchall()
        return [dict(r) for r in rows]

    def last_customer_message(self, conv_id: str) -> tuple[int, str] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, text FROM display_messages WHERE conv_id = ? AND sender = 'customer' "
                "ORDER BY id DESC LIMIT 1",
                (conv_id,),
            ).fetchone()
        return (int(row["id"]), str(row["text"])) if row else None

    # the shopping bag ------------------------------------------------------------------

    def bag(self, conv_id: str) -> list[tuple[str, str, int]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT product_id, size, qty FROM bag_items WHERE conv_id = ? ORDER BY rowid",
                (conv_id,),
            ).fetchall()
        return [(r["product_id"], r["size"], int(r["qty"])) for r in rows]

    def bag_add(self, conv_id: str, product_id: str, size: str, qty: int) -> None:
        with self._tx() as db:
            db.execute(
                "INSERT INTO bag_items (conv_id, product_id, size, qty) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (conv_id, product_id, size) DO UPDATE SET qty = MIN(qty + ?, 5)",
                (conv_id, product_id, size, qty, qty),
            )

    def bag_remove(self, conv_id: str, product_id: str) -> int:
        with self._tx() as db:
            cur = db.execute(
                "DELETE FROM bag_items WHERE conv_id = ? AND product_id = ?",
                (conv_id, product_id),
            )
            return cur.rowcount

    # tickets -------------------------------------------------------------------------

    def open_ticket(self, conv_id: str, reason: str, summary: str, language: str | None) -> int:
        with self._tx() as db:
            existing = db.execute(
                "SELECT id FROM tickets WHERE conv_id = ? AND status != 'closed'", (conv_id,)
            ).fetchone()
            if existing:
                db.execute(
                    "UPDATE tickets SET reason = ?, summary = ? WHERE id = ?",
                    (reason, summary, existing["id"]),
                )
                return int(existing["id"])
            cur = db.execute(
                "INSERT INTO tickets (conv_id, reason, summary, language, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (conv_id, reason, summary, language, now_iso()),
            )
            return int(cur.lastrowid or 0)

    def tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT t.*, c.status AS conversation_status FROM tickets t "
            "JOIN conversations c ON c.id = t.conv_id"
        )
        args: tuple[Any, ...] = ()
        if status:
            sql += " WHERE t.status = ?"
            args = (status,)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY t.id DESC", args).fetchall()
        return [dict(r) for r in rows]

    def ticket_for(self, conv_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM tickets WHERE conv_id = ? ORDER BY id DESC LIMIT 1", (conv_id,)
            ).fetchone()
        return dict(row) if row else None

    def set_ticket_status(self, conv_id: str, status: str) -> None:
        with self._tx() as db:
            db.execute(
                "UPDATE tickets SET status = ? WHERE conv_id = ? AND status != 'closed'",
                (status, conv_id),
            )

    # returns -------------------------------------------------------------------------

    def create_return(
        self, conv_id: str, order_id: str, sku: str, reason: str, after_message: int
    ) -> str:
        return_id = "RT-" + secrets.token_hex(3).upper()
        with self._tx() as db:
            db.execute(
                "UPDATE returns SET status = 'cancelled' WHERE conv_id = ? AND status = 'draft'",
                (conv_id,),
            )
            db.execute(
                "INSERT INTO returns (id, conv_id, order_id, sku, reason, status, "
                "created_after_message, created_at) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?)",
                (return_id, conv_id, order_id, sku, reason, after_message, now_iso()),
            )
        return return_id

    def get_return(self, return_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM returns WHERE id = ?", (return_id,)).fetchone()
        return dict(row) if row else None

    def set_return_status(self, return_id: str, status: ReturnStatus) -> None:
        with self._tx() as db:
            db.execute("UPDATE returns SET status = ? WHERE id = ?", (status, return_id))

    def returns(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM returns"
        args: tuple[Any, ...] = ()
        if status:
            sql, args = sql + " WHERE status = ?", (status,)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY created_at DESC", args).fetchall()
        return [dict(r) for r in rows]

    # insights --------------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        """Totals for the inbox's Insights page. Counts only, no message text."""

        def grouped(sql: str) -> dict[str, int]:
            rows = self._db.execute(sql).fetchall()
            return {str(r[0]): int(r[1]) for r in rows}

        with self._lock:
            totals = self._db.execute(
                "SELECT COUNT(*), COALESCE(SUM(customer_messages), 0), "
                "COALESCE(SUM(failed_verifications), 0), COALESCE(SUM(cost_usd), 0), "
                "COALESCE(SUM(CASE WHEN verified_orders != '[]' THEN 1 ELSE 0 END), 0) "
                # A chat counts once the customer has written something.
                "FROM conversations WHERE customer_messages > 0"
            ).fetchone()
            languages = grouped(
                "SELECT language, COUNT(*) FROM conversations WHERE language IS NOT NULL "
                "GROUP BY language ORDER BY 2 DESC"
            )
            statuses = grouped(
                "SELECT status, COUNT(*) FROM conversations WHERE customer_messages > 0 "
                "GROUP BY status"
            )
            handoffs = grouped(
                "SELECT reason, COUNT(*) FROM tickets GROUP BY reason ORDER BY 2 DESC"
            )
            returns = grouped("SELECT status, COUNT(*) FROM returns GROUP BY status")
            calls = self._db.execute(
                "SELECT content FROM api_messages WHERE role = 'assistant' "
                "AND content LIKE '%tool_use%'"
            ).fetchall()
        tools: dict[str, int] = {}
        for (content,) in calls:
            for block in json.loads(content):
                if block.get("type") == "tool_use":
                    tools[block["name"]] = tools.get(block["name"], 0) + 1
        return {
            "conversations": int(totals[0]),
            "customer_messages": int(totals[1]),
            "failed_verifications": int(totals[2]),
            "cost_usd": round(float(totals[3]), 5),
            "chats_with_verified_order": int(totals[4]),
            "handed_to_person": sum(handoffs.values()),
            "languages": languages,
            "statuses": statuses,
            "handoff_reasons": handoffs,
            "returns": returns,
            "tool_calls": dict(sorted(tools.items(), key=lambda kv: -kv[1])),
        }

    def returns_for(self, order_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM returns WHERE order_id = ? AND status IN ('pending', 'approved')",
                (order_id,),
            ).fetchall()
        return [dict(r) for r in rows]
