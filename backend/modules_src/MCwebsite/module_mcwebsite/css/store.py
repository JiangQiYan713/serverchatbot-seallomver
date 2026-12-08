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
    # 2.0.0-alpha.1: entries published by players wait for an OP (approved = 0);
    # a player's new content for an approved entry waits in pending_css.
    COLUMNS = (("css_library", "approved", "INTEGER NOT NULL DEFAULT 1"),
               ("css_library", "pending_css", "TEXT"))

    def css_entries(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT id, name, category, description, author, created, updated, length(css) AS size, "
            "approved, pending_css IS NOT NULL AS has_pending "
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

    def add_css(self, name: str, category: str, description: str, css: str, author: str,
                approved: bool = True) -> int:
        """Raises ValueError when the name is taken."""
        assert category in CATEGORIES
        now = time.time()
        try:
            with self._connection:
                cursor = self._connection.execute(
                    "INSERT INTO css_library (name, name_key, category, description, css, author, created, updated, "
                    "approved) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (name, name.casefold(), category, description, css, author.casefold(), now, now, int(approved)),
                )
        except sqlite3.IntegrityError as error:
            raise ValueError(f"名称“{name}”已经被使用") from error
        return int(cursor.lastrowid or 0)

    def update_css(self, entry_id: int, **changes: Any) -> None:
        allowed = {"name", "category", "description", "css", "pending_css", "approved"}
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

    def approve_css(self, entry_id: int) -> None:
        """Approve a new entry, or the new content waiting for an approved one."""
        with self._connection:
            self._connection.execute(
                "UPDATE css_library SET css = COALESCE(pending_css, css), pending_css = NULL, approved = 1, updated = ? "
                "WHERE id = ?", (time.time(), entry_id))

    def reject_css_change(self, entry_id: int) -> None:
        with self._connection:
            self._connection.execute("UPDATE css_library SET pending_css = NULL WHERE id = ?", (entry_id,))

    def css_pending_count(self) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM css_library WHERE approved = 0 OR pending_css IS NOT NULL").fetchone()
        return int(row[0])
