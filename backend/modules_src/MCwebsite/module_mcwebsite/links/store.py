"""其他功能 buttons: where each one forwards to (kept in website.db, set by owners)."""
from __future__ import annotations

import secrets
import time
from typing import Any

FIELDS = ("id", "slug", "label", "description", "scheme", "host", "port", "path", "access", "isolate", "sort",
          "updated_by", "updated_at")


class LinkStore:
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
