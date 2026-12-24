"""birthday.db: birthdays (month and day, bound to the game name), the greetings already sent and the gifts
(website.db's tables of the same names before module_MCwebsite 2.12.0-beta.1)."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

LEGACY_TABLES = {
    "birthdays": ("name_key", "name", "month", "day", "public", "updated"),
    "birthday_greetings": ("name_key", "server", "date"),
    "birthday_gifts": ("id", "name", "servers", "commands", "enabled", "updated", "updated_by"),
}


class BirthdayStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.executescript(self.TABLES)
            self._connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def close(self) -> None:
        self._connection.close()

    def migrated(self) -> bool:
        return self._connection.execute("SELECT 1 FROM meta WHERE key = 'migrated'").fetchone() is not None

    def copy_legacy(self, tables: dict[str, list[dict[str, Any]]]) -> dict[str, int]:
        """Once: module_MCwebsite's birthday tables, row for row (gift ids kept)."""
        counts = {}
        with self._connection:
            for table, columns in LEGACY_TABLES.items():
                rows = tables.get(table) or []
                marks = ", ".join("?" * len(columns))
                self._connection.executemany(
                    f"INSERT OR IGNORE INTO {table} ({', '.join(columns)}) VALUES ({marks})",
                    [tuple(row.get(c) for c in columns) for row in rows])
                counts[table] = len(rows)
            self._connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated', ?)",
                                     (json.dumps(counts),))
        return counts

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
