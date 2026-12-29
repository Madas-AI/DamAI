"""Хранилище сессий и заказов. SQLite по умолчанию; для PostgreSQL достаточно заменить класс с теми же методами."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Protocol


class SessionStore(Protocol):
    def load(self, session_id: str) -> str | None: ...
    def save(self, session_id: str, state: str) -> None: ...
    def delete(self, session_id: str) -> None: ...


class OrderGateway(Protocol):
    """Куда уходит подтверждённый заказ. Во второй фазе здесь будет панель оператора."""
    def submit(self, order: dict) -> str: ...
    def get(self, number: str) -> dict | None: ...


class MemoryStore:
    def __init__(self):
        self.sessions: dict[str, str] = {}
        self.orders: dict[str, dict] = {}

    def load(self, session_id):
        return self.sessions.get(session_id)

    def save(self, session_id, state):
        self.sessions[session_id] = state

    def delete(self, session_id):
        self.sessions.pop(session_id, None)

    def submit(self, order):
        number = f"DM-{1001 + len(self.orders)}"
        self.orders[number] = json.loads(json.dumps(order, ensure_ascii=False))
        return number

    def get(self, number):
        return self.orders.get(number)


class SqliteStore:
    """Одно соединение под блокировкой: для прототипа с одним процессом этого достаточно."""

    def __init__(self, path: str, ttl_days: int = 7):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.ttl = timedelta(days=ttl_days)
        with self.lock, self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, state TEXT NOT NULL, updated_at TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL, created_at TEXT NOT NULL)")

    def load(self, session_id):
        with self.lock:
            row = self.db.execute("SELECT state FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return row[0] if row else None

    def save(self, session_id, state):
        now = datetime.now(timezone.utc)
        with self.lock, self.db:
            self.db.execute("INSERT INTO sessions VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
                            (session_id, state, now.isoformat()))
            self.db.execute("DELETE FROM sessions WHERE updated_at < ?", ((now - self.ttl).isoformat(),))

    def delete(self, session_id):
        with self.lock, self.db:
            self.db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def submit(self, order):
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO orders (payload, created_at) VALUES (?, ?)", (json.dumps(order, ensure_ascii=False), datetime.now(timezone.utc).isoformat()))
        return f"DM-{1000 + cur.lastrowid}"

    def get(self, number):
        try:
            row_id = int(number.removeprefix("DM-")) - 1000
        except ValueError:
            return None
        with self.lock:
            row = self.db.execute("SELECT payload FROM orders WHERE id = ?", (row_id,)).fetchone()
        return json.loads(row[0]) if row else None
