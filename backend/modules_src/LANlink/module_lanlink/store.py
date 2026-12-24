"""lanlink.db: the 其他功能 buttons, where each one forwards to (set by owners; website.db's lan_links
before module_MCwebsite 2.12.0-beta.1, copied once with the same ids and slugs)."""
from __future__ import annotations

import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

FIELDS = ("id", "slug", "label", "description", "scheme", "host", "port", "path", "access", "isolate", "sort",
          "updated_by", "updated_at")


class LinkStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        with self._connection:
            self._connection.executescript(self.TABLES)
            self._connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def close(self) -> None:
        self._connection.close()

    def migrated(self) -> bool:
        return self._connection.execute("SELECT 1 FROM meta WHERE key = 'migrated'").fetchone() is not None

    def copy_legacy(self, rows: list[dict[str, Any]]) -> int:
        """Once: module_MCwebsite's lan_links (same ids and slugs, so open tabs and bookmarks keep working)."""
        marks = ", ".join("?" * len(FIELDS))
        with self._connection:
            self._connection.executemany(
                f"INSERT OR IGNORE INTO lan_links ({', '.join(FIELDS)}) VALUES ({marks})",
                [tuple(row.get(c) for c in FIELDS) for row in rows if row.get("slug")])
            self._connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated', ?)", (str(len(rows)),))
        return len(rows)

    TABLES = """
    CREATE TABLE IF NOT EXISTS lan_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        scheme TEXT NOT NULL,
        host TEXT NOT NULL,
        port INTEGER NOT NULL,
        path TEXT NOT NULL DEFAULT '/',
        access TEXT NOT NULL DEFAULT 'player',
        isolate INTEGER NOT NULL DEFAULT 1,
        sort INTEGER NOT NULL DEFAULT 0,
        updated_by TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL DEFAULT 0
    );
    """

    def lan_links(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(f"SELECT {', '.join(FIELDS)} FROM lan_links ORDER BY sort, id").fetchall()
        return [{**dict(zip(FIELDS, row, strict=True)), "isolate": bool(row[9])} for row in rows]

    def lan_link(self, link_id: int) -> dict[str, Any] | None:
        return next((link for link in self.lan_links() if link["id"] == link_id), None)

    def lan_link_by_slug(self, slug: str) -> dict[str, Any] | None:
        return next((link for link in self.lan_links() if link["slug"] == slug), None)

    def save_lan_link(self, link_id: int | None, values: dict[str, Any], who: str) -> int:
        columns = ("label", "description", "scheme", "host", "port", "path", "access", "isolate", "sort")
        params = [values[c] if c != "isolate" else int(values[c]) for c in columns]
        with self._connection:
            if link_id is None:
                # The address never shows in the page or the URL: the button opens /lan/<key>/<slug>/
                cursor = self._connection.execute(
                    f"INSERT INTO lan_links (slug, {', '.join(columns)}, updated_by, updated_at) "
                    f"VALUES (?, {', '.join('?' for _ in columns)}, ?, ?)",
                    (secrets.token_urlsafe(9), *params, who, time.time()))
                return int(cursor.lastrowid)
            self._connection.execute(
                f"UPDATE lan_links SET {', '.join(c + ' = ?' for c in columns)}, updated_by = ?, updated_at = ? "
                "WHERE id = ?", (*params, who, time.time(), link_id))
            return link_id

    def delete_lan_link(self, link_id: int) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM lan_links WHERE id = ?", (link_id,))
