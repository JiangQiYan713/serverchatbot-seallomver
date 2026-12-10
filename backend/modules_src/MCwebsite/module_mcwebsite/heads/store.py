"""Player heads (the face of the skin, 64×64) for chat bubbles and lists."""
from __future__ import annotations

import time


class HeadStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS heads (
        name_key TEXT PRIMARY KEY,
        png BLOB NOT NULL,
        texture TEXT NOT NULL DEFAULT '',
        fetched REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS head_textures (
        name_key TEXT PRIMARY KEY,
        texture TEXT NOT NULL,
        seen REAL NOT NULL
    );
    """

    def head(self, name: str) -> tuple[bytes, str, float] | None:
        row = self._connection.execute("SELECT png, texture, fetched FROM heads WHERE name_key = ?",
                                       (name.casefold(),)).fetchone()
        return (bytes(row[0]), str(row[1]), float(row[2])) if row is not None else None

    def save_head(self, name: str, png: bytes, texture: str) -> None:
        with self._connection:
            self._connection.execute("INSERT OR REPLACE INTO heads VALUES (?, ?, ?, ?)",
                                     (name.casefold(), png, texture, time.time()))

    def known_texture(self, name: str) -> str:
        row = self._connection.execute("SELECT texture FROM head_textures WHERE name_key = ?",
                                       (name.casefold(),)).fetchone()
        return str(row[0]) if row is not None else ""

    def remember_texture(self, name: str, texture: str) -> bool:
        """True when it changed (the cached head is then out of date)."""
        if self.known_texture(name) == texture:
            return False
        with self._connection:
            self._connection.execute("INSERT OR REPLACE INTO head_textures VALUES (?, ?, ?)",
                                     (name.casefold(), texture, time.time()))
        return True
