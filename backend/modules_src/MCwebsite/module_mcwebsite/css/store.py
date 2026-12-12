"""Public CSS library (stylesheets players published under a unique name) and
every player's own CSS: three slots, one of which is in use."""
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
    # 2.0.0-alpha.2: each player's own CSS lives in three slots (the old single
    # accounts.css moves into slot 1 the first time it is read).
    TABLES += """
    CREATE TABLE IF NOT EXISTS css_slots (
        name_key TEXT NOT NULL,
        slot INTEGER NOT NULL,
        title TEXT NOT NULL DEFAULT '',
        css TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        updated REAL NOT NULL,
        PRIMARY KEY (name_key, slot)
    );
    """
    COLUMNS = (("css_library", "approved", "INTEGER NOT NULL DEFAULT 1"),
               ("css_library", "pending_css", "TEXT"),
               # 2.2.0: the public content's revision (+1 whenever the CSS in use changes), and per
               # slot the revision it was loaded at, a skipped revision and "no more update notices"
               ("css_library", "revision", "INTEGER NOT NULL DEFAULT 1"),
               ("css_slots", "source_revision", "INTEGER NOT NULL DEFAULT 0"),
               ("css_slots", "skip_revision", "INTEGER NOT NULL DEFAULT 0"),
               ("css_slots", "no_updates", "INTEGER NOT NULL DEFAULT 0"))

    def css_entries(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT id, name, category, description, author, created, updated, length(css) AS size, "
            "approved, pending_css IS NOT NULL AS has_pending, revision, substr(css, 1, 8192) AS head "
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

    def css_pending_by(self, author: str) -> int:
        """Entries (or changes) of this author still waiting for review."""
        row = self._connection.execute(
            "SELECT COUNT(*) FROM css_library WHERE author = ? AND (approved = 0 OR pending_css IS NOT NULL)",
            (author.casefold(),)).fetchone()
        return int(row[0])

    # ---------------------------------------------------------------- slots

    def css_slots(self, name: str) -> dict[int, dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT slot, title, css, source, updated, source_revision, skip_revision, no_updates FROM css_slots "
            "WHERE name_key = ?", (name.casefold(),)
        ).fetchall()
        return {int(row["slot"]): dict(row) for row in rows}

    def save_css_slot(self, name: str, slot: int, *, css: str, title: str = "", source: str = "") -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO css_slots (name_key, slot, title, css, source, updated) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(name_key, slot) DO UPDATE SET title = excluded.title, css = excluded.css, "
                "source = excluded.source, updated = excluded.updated",
                (name.casefold(), slot, title, css, source, time.time()))

    def set_css_slot_source(self, name: str, slot: int, source: str) -> None:
        with self._connection:
            self._connection.execute("UPDATE css_slots SET source = ? WHERE name_key = ? AND slot = ?",
                                     (source, name.casefold(), slot))

    def clear_css_slot(self, name: str, slot: int) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM css_slots WHERE name_key = ? AND slot = ?", (name.casefold(), slot))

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
        if "css" in fields:
            assignments += ", revision = revision + 1"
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
                "UPDATE css_library SET css = COALESCE(pending_css, css), revision = revision + (pending_css IS NOT NULL), "
                "pending_css = NULL, approved = 1, updated = ? WHERE id = ?", (time.time(), entry_id))

    def reject_css_change(self, entry_id: int) -> None:
        with self._connection:
            self._connection.execute("UPDATE css_library SET pending_css = NULL WHERE id = ?", (entry_id,))

    def css_pending_count(self) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM css_library WHERE approved = 0 OR pending_css IS NOT NULL").fetchone()
        return int(row[0])

    def set_css_slot_tracking(self, name: str, slot: int, **values: int) -> None:
        """source_revision / skip_revision / no_updates of a slot."""
        assert set(values) <= {"source_revision", "skip_revision", "no_updates"}
        if not values:
            return
        with self._connection:
            self._connection.execute(
                f"UPDATE css_slots SET {', '.join(f'{k} = ?' for k in values)} WHERE name_key = ? AND slot = ?",
                (*values.values(), name.casefold(), slot))
