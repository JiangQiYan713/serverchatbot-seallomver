"""Public CSS library: stylesheets players published under a unique name."""
from __future__ import annotations

import sqlite3
import time
from typing import Any

CATEGORIES = {"light": "浅色", "dark": "深色", "other": "其它"}


class CssStore:
    """css_library: id, name (unique, case-insensitive), category, css, author."""

    TABLES = """
    CREATE TABLE IF NOT EXISTS css_library (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE,
        category TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        css TEXT NOT NULL,
        author TEXT NOT NULL,
        created REAL NOT NULL,
        updated REAL NOT NULL
    );
    """

    def css_entries(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT id, name, category, description, author, created, updated, length(css) AS size "
            "FROM css_library ORDER BY updated DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    def css_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM css_library WHERE id = ?", (entry_id,)).fetchone()
        return dict(row) if row is not None else None

    def css_count_by(self, author: str) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM css_library WHERE author = ?", (author.casefold(),)
        ).fetchone()
        return int(row[0])

    def add_css(self, name: str, category: str, description: str, css: str, author: str) -> int:
        """Raises ValueError when the name is taken."""
        assert category in CATEGORIES
        now = time.time()
        try:
            with self._connection:
                cursor = self._connection.execute(
                    "INSERT INTO css_library (name, name_key, category, description, css, author, created, updated) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (name, name.casefold(), category, description, css, author.casefold(), now, now),
                )
        except sqlite3.IntegrityError as error:
            raise ValueError(f"名称“{name}”已经被使用") from error
        return int(cursor.lastrowid or 0)

    def update_css(self, entry_id: int, **changes: Any) -> None:
        allowed = {"name", "category", "description", "css"}
        fields = {k: v for k, v in changes.items() if k in allowed}
        if "name" in fields:
            fields["name_key"] = fields["name"].casefold()
        if not fields:
            return
        fields["updated"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in fields)
        try:
            with self._connection:
                self._connection.execute(f"UPDATE css_library SET {assignments} WHERE id = ?",
                                         (*fields.values(), entry_id))
        except sqlite3.IntegrityError as error:
            raise ValueError(f"名称“{changes.get('name')}”已经被使用") from error

    def delete_css(self, entry_id: int) -> bool:
        with self._connection:
            cursor = self._connection.execute("DELETE FROM css_library WHERE id = ?", (entry_id,))
        return cursor.rowcount > 0
