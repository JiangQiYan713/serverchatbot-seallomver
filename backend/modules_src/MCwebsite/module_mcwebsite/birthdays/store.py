"""Birthdays (month and day, bound to the game name) and the greetings already sent."""
from __future__ import annotations

import json
import time
from typing import Any


class BirthdayStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS birthdays (
        name_key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        month INTEGER NOT NULL,
        day INTEGER NOT NULL,
        public INTEGER NOT NULL DEFAULT 1,
        updated REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS birthday_greetings (
        name_key TEXT NOT NULL,
        server TEXT NOT NULL,
        date TEXT NOT NULL,
        PRIMARY KEY (name_key, server, date)
    );
    CREATE TABLE IF NOT EXISTS birthday_gifts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        servers TEXT NOT NULL DEFAULT '[]',
        commands TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1,
        updated REAL NOT NULL,
        updated_by TEXT NOT NULL
    );
    """

    def birthday(self, name: str) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM birthdays WHERE name_key = ?", (name.casefold(),)).fetchone()
        return dict(row) if row is not None else None

    def birthdays(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._connection.execute("SELECT * FROM birthdays ORDER BY month, day, name_key")]

    def set_birthday(self, name: str, month: int, day: int, public: bool) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO birthdays (name_key, name, month, day, public, updated) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name_key) DO UPDATE SET name = excluded.name, month = excluded.month, "
                "day = excluded.day, public = excluded.public, updated = excluded.updated",
                (name.casefold(), name, month, day, int(public), time.time()))

    def delete_birthday(self, name: str) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM birthdays WHERE name_key = ?", (name.casefold(),))

    def greeted(self, name: str, server: str, date: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM birthday_greetings WHERE name_key = ? AND server = ? AND date = ?",
            (name.casefold(), server, date)).fetchone()
        return row is not None

    def mark_greeted(self, name: str, server: str, date: str) -> None:
        with self._connection:
            self._connection.execute("INSERT OR IGNORE INTO birthday_greetings VALUES (?, ?, ?)",
                                     (name.casefold(), server, date))
            # keep a few days only
            self._connection.execute("DELETE FROM birthday_greetings WHERE date < ?",
                                     (time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400)),))

    # ------------------------------------------------------------ gifts

    def birthday_gifts(self) -> list[dict[str, Any]]:
        rows = self._connection.execute("SELECT * FROM birthday_gifts ORDER BY id").fetchall()
        return [{**dict(row), "servers": json.loads(row["servers"] or "[]"), "enabled": bool(row["enabled"])}
                for row in rows]

    def birthday_gift(self, gift_id: int) -> dict[str, Any] | None:
        return next((g for g in self.birthday_gifts() if g["id"] == gift_id), None)

    def save_birthday_gift(self, gift_id: int | None, name: str, servers: list[str], commands: str,
                           enabled: bool, actor: str) -> int:
        values = (name, json.dumps(servers, ensure_ascii=False), commands, int(enabled), time.time(), actor.casefold())
        with self._connection:
            if gift_id is None:
                cursor = self._connection.execute(
                    "INSERT INTO birthday_gifts (name, servers, commands, enabled, updated, updated_by) "
                    "VALUES (?, ?, ?, ?, ?, ?)", values)
                return int(cursor.lastrowid or 0)
            self._connection.execute(
                "UPDATE birthday_gifts SET name = ?, servers = ?, commands = ?, enabled = ?, updated = ?, updated_by = ? "
                "WHERE id = ?", (*values, gift_id))
            return gift_id

    def delete_birthday_gift(self, gift_id: int) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM birthday_gifts WHERE id = ?", (gift_id,))
