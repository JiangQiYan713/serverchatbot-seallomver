"""Skin library copies."""
from __future__ import annotations

import hashlib
import time
from typing import Any

from ..core.records import SKIN_FIELDS, VARIANTS


class SkinStore:
    """Skin library copies, and who uploaded which skin to a server's SkinsRestorer."""

    TABLES = """
    CREATE TABLE IF NOT EXISTS server_skins (
        server TEXT NOT NULL,
        name TEXT NOT NULL,
        uploader TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        texture_url TEXT NOT NULL DEFAULT '',
        created REAL NOT NULL,
        delete_requested REAL NOT NULL DEFAULT 0,
        delete_reason TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (server, name)
    );
    """

    def server_skin_rows(self, server: str) -> dict[str, dict[str, Any]]:
        rows = self._connection.execute("SELECT * FROM server_skins WHERE server = ?", (server,)).fetchall()
        return {row["name"]: dict(row) for row in rows}

    def add_server_skin(self, server: str, name: str, uploader: str, sha256: str, texture_url: str) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO server_skins (server, name, uploader, sha256, texture_url, created) "
                "VALUES (?, ?, ?, ?, ?, ?)", (server, name, uploader.casefold(), sha256, texture_url, time.time()))

    def request_server_skin_delete(self, server: str, name: str, reason: str) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE server_skins SET delete_requested = ?, delete_reason = ? WHERE server = ? AND name = ?",
                (time.time(), reason, server, name))

    def clear_server_skin_request(self, server: str, name: str) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE server_skins SET delete_requested = 0, delete_reason = '' WHERE server = ? AND name = ?",
                (server, name))

    def forget_server_skins(self, server: str, keep: set[str]) -> None:
        """Drops records of skins no longer on the server."""
        with self._connection:
            for name in set(self.server_skin_rows(server)) - keep:
                self._connection.execute("DELETE FROM server_skins WHERE server = ? AND name = ?", (server, name))

    def pending_skin_requests(self) -> int:
        row = self._connection.execute("SELECT COUNT(*) FROM server_skins WHERE delete_requested > 0").fetchone()
        return int(row[0])

    def skin_library_initialized(self, name: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM skin_library WHERE name_key = ?", (name.casefold(),)
        ).fetchone()
        return row is not None

    def mark_skin_library(self, name: str) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO skin_library VALUES (?, ?)", (name.casefold(), time.time())
            )

    def skins(self, name: str) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            f"SELECT {SKIN_FIELDS} FROM skins WHERE name_key = ? ORDER BY id", (name.casefold(),)
        ).fetchall()
        return [{**dict(row), "active": bool(row["active"])} for row in rows]

    def skin_png(self, name: str, skin_id: int) -> tuple[bytes, str] | None:
        row = self._connection.execute(
            "SELECT png, variant FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
        ).fetchone()
        return (bytes(row["png"]), str(row["variant"])) if row is not None else None

    def active_skin(self, name: str) -> tuple[int, bytes, str] | None:
        row = self._connection.execute(
            "SELECT id, png, variant FROM skins WHERE name_key = ? AND active = 1", (name.casefold(),)
        ).fetchone()
        return (int(row["id"]), bytes(row["png"]), str(row["variant"])) if row is not None else None

    def add_skin(
        self, name: str, label: str, variant: str, png: bytes, *, active: bool = False,
        texture_url: str = "",
    ) -> int:
        assert variant in VARIANTS
        with self._connection:
            if active:
                self._connection.execute(
                    "UPDATE skins SET active = 0 WHERE name_key = ?", (name.casefold(),)
                )
            cursor = self._connection.execute(
                "INSERT INTO skins (name_key, label, variant, png, sha256, created, active, texture_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name.casefold(), label, variant, png, hashlib.sha256(png).hexdigest(), time.time(),
                 1 if active else 0, texture_url),
            )
        return int(cursor.lastrowid or 0)

    def update_skin(self, name: str, skin_id: int, *, label: str | None = None,
                    variant: str | None = None) -> bool:
        changes, values = [], []
        if label is not None:
            changes.append("label = ?")
            values.append(label)
        if variant is not None:
            assert variant in VARIANTS
            # The signed in-game texture no longer matches a changed arm model.
            changes += ["variant = ?", "texture_url = ''"]
            values.append(variant)
        if not changes:
            return False
        with self._connection:
            cursor = self._connection.execute(
                f"UPDATE skins SET {', '.join(changes)} WHERE name_key = ? AND id = ?",
                (*values, name.casefold(), skin_id),
            )
        return cursor.rowcount > 0

    def delete_skin(self, name: str, skin_id: int) -> bool:
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
            )
        return cursor.rowcount > 0

    def activate_skin(self, name: str, skin_id: int, texture_url: str = "") -> bool:
        with self._connection:
            exists = self._connection.execute(
                "SELECT 1 FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
            ).fetchone()
            if exists is None:
                return False
            self._connection.execute("UPDATE skins SET active = 0 WHERE name_key = ?", (name.casefold(),))
            self._connection.execute(
                "UPDATE skins SET active = 1, texture_url = CASE WHEN ? = '' THEN texture_url ELSE ? END "
                "WHERE name_key = ? AND id = ?",
                (texture_url, texture_url, name.casefold(), skin_id),
            )
        return True
