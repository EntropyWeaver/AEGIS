"""Persistent reservations and usage accounting for one capped pilot."""

import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from decimal import Decimal, ROUND_CEILING
from pathlib import Path


class BudgetDenied(Exception):
    pass


@dataclass(frozen=True)
class Price:
    model: str = "gpt-5.4-mini-2026-03-17"
    input_per_million: str = "0.75"
    cached_per_million: str = "0.075"
    output_per_million: str = "4.50"
    checked_on: str = "2026-11-26"

    def micros(self, input_tokens: int, cached_tokens: int, output_tokens: int) -> int:
        if not 0 <= cached_tokens <= input_tokens or output_tokens < 0:
            raise ValueError("Invalid token usage")
        total = (
            (input_tokens - cached_tokens) * Decimal(self.input_per_million)
            + cached_tokens * Decimal(self.cached_per_million)
            + output_tokens * Decimal(self.output_per_million)
        )
        return int(total.to_integral_value(rounding=ROUND_CEILING))


class Ledger:
    def __init__(self, path: Path, cap_micros: int, price: Price) -> None:
        if cap_micros <= 0:
            raise ValueError("The run cap must be positive")
        self.path = path
        self.cap = cap_micros
        self.price = price
        config = json.dumps({"cap_micros": cap_micros, "price": asdict(price)}, sort_keys=True)
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, value TEXT)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS calls (
                    id INTEGER PRIMARY KEY,
                    label TEXT NOT NULL,
                    reserved INTEGER NOT NULL,
                    estimate_input INTEGER NOT NULL,
                    output_limit INTEGER NOT NULL,
                    cost INTEGER,
                    input_tokens INTEGER,
                    cached_tokens INTEGER,
                    output_tokens INTEGER,
                    reasoning_tokens INTEGER,
                    response_id TEXT
                )
            """)
            db.execute("INSERT OR IGNORE INTO config VALUES (1, ?)", (config,))
            if db.execute("SELECT value FROM config WHERE id=1").fetchone()[0] != config:
                raise ValueError("Ledger already has a different cap or pricing configuration")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _totals(db) -> tuple[int, int, int]:
        row = db.execute("""
            SELECT COALESCE(SUM(cost), 0),
                   COALESCE(SUM(CASE WHEN cost IS NULL THEN reserved ELSE 0 END), 0),
                   COUNT(*) FROM calls
        """).fetchone()
        return tuple(row)

    def reserve(self, label: str, input_tokens: int, output_limit: int) -> int:
        reservation = self.price.micros(input_tokens, 0, output_limit)
        with self._transaction() as db:
            paid, pending, _ = self._totals(db)
            if paid + pending + reservation > self.cap:
                raise BudgetDenied("run_cap")
            cursor = db.execute(
                "INSERT INTO calls(label,reserved,estimate_input,output_limit) VALUES (?,?,?,?)",
                (label, reservation, input_tokens, output_limit),
            )
            return cursor.lastrowid

    def settle(
        self, call: int, *, input_tokens: int, cached_tokens: int, output_tokens: int,
        reasoning_tokens: int, response_id: str | None,
    ) -> int:
        cost = self.price.micros(input_tokens, cached_tokens, output_tokens)
        with self._transaction() as db:
            cursor = db.execute("""
                UPDATE calls SET cost=?, input_tokens=?, cached_tokens=?, output_tokens=?,
                    reasoning_tokens=?, response_id=? WHERE id=? AND cost IS NULL
            """, (cost, input_tokens, cached_tokens, output_tokens, reasoning_tokens, response_id, call))
            if cursor.rowcount != 1:
                raise ValueError("Unknown or already settled reservation")
        return cost

    def totals(self) -> dict[str, int]:
        with closing(sqlite3.connect(self.path)) as db:
            confirmed, pending, calls = self._totals(db)
        return {
            "cap_micros": self.cap, "confirmed_micros": confirmed, "pending_micros": pending,
            "reserved_calls": calls,
        }
