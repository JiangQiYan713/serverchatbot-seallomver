"""resourcepack.db: a folder tree and the packs in it."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent INTEGER,                 -- NULL = top level
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS packs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sha1 TEXT NOT NULL,
    size INTEGER NOT NULL,
    folder INTEGER,                 -- NULL = top level
    uploaded REAL NOT NULL,
    uploader TEXT NOT NULL,
    pack_format INTEGER,
    description TEXT NOT NULL DEFAULT '',
    warnings TEXT NOT NULL DEFAULT '',
    downloads INTEGER NOT NULL DEFAULT 0,
    last_download REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS packs_sha1 ON packs(sha1);
"""


class PackStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.executescript(SCHEMA)

    def close(self) -> None:
        self._connection.close()

    # ------------------------------------------------------------ folders

    def folders(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._connection.execute("SELECT id, parent, name FROM folders ORDER BY name COLLATE NOCASE")]

    def folder(self, folder_id: int | None) -> dict[str, Any] | None:
        if folder_id is None:
            return None
        row = self._connection.execute("SELECT id, parent, name FROM folders WHERE id = ?", (folder_id,)).fetchone()
        return dict(row) if row else None

    def ancestors(self, folder_id: int | None) -> list[int]:
        """The folder and every folder above it."""
        chain, seen = [], set()
        while folder_id is not None and folder_id not in seen:
            seen.add(folder_id)
            chain.append(folder_id)
            row = self.folder(folder_id)
            folder_id = row["parent"] if row else None
        return chain

    def add_folder(self, name: str, parent: int | None) -> int:
        with self._connection:
            return int(self._connection.execute("INSERT INTO folders (parent, name) VALUES (?, ?)", (parent, name)).lastrowid)

    def update_folder(self, folder_id: int, *, name: str | None = None, parent: Any = ...) -> None:
        with self._connection:
            if name is not None:
                self._connection.execute("UPDATE folders SET name = ? WHERE id = ?", (name, folder_id))
            if parent is not ...:
                self._connection.execute("UPDATE folders SET parent = ? WHERE id = ?", (parent, folder_id))

    def delete_folder(self, folder_id: int) -> None:
        """Its sub-folders and packs move up to its parent."""
        row = self.folder(folder_id)
        if row is None:
            return
        with self._connection:
            self._connection.execute("UPDATE folders SET parent = ? WHERE parent = ?", (row["parent"], folder_id))
            self._connection.execute("UPDATE packs SET folder = ? WHERE folder = ?", (row["parent"], folder_id))
            self._connection.execute("DELETE FROM folders WHERE id = ?", (folder_id,))

    # ------------------------------------------------------------ packs

    def packs(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._connection.execute("SELECT * FROM packs ORDER BY uploaded DESC")]

    def pack(self, pack_id: int) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM packs WHERE id = ?", (pack_id,)).fetchone()
        return dict(row) if row else None

    def by_sha1(self, sha1: str) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM packs WHERE sha1 = ? ORDER BY id LIMIT 1", (sha1,)).fetchone()
        return dict(row) if row else None

    def add_pack(self, *, name: str, sha1: str, size: int, folder: int | None, uploader: str,
                 pack_format: int | None, description: str, warnings: list[str]) -> int:
        with self._connection:
            return int(self._connection.execute(
                "INSERT INTO packs (name, sha1, size, folder, uploaded, uploader, pack_format, description, warnings) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, sha1, size, folder, time.time(), uploader, pack_format, description, "\n".join(warnings))).lastrowid)

    def update_pack(self, pack_id: int, *, name: str | None = None, folder: Any = ...) -> None:
        with self._connection:
            if name is not None:
                self._connection.execute("UPDATE packs SET name = ? WHERE id = ?", (name, pack_id))
            if folder is not ...:
                self._connection.execute("UPDATE packs SET folder = ? WHERE id = ?", (folder, pack_id))

    def delete_pack(self, pack_id: int) -> str | None:
        """Removes the entry; the sha1 when no other entry uses that file any more (delete it then)."""
        row = self.pack(pack_id)
        if row is None:
            return None
        with self._connection:
            self._connection.execute("DELETE FROM packs WHERE id = ?", (pack_id,))
        return None if self.by_sha1(row["sha1"]) else row["sha1"]

    def downloaded(self, sha1: str) -> None:
        with self._connection:
            self._connection.execute("UPDATE packs SET downloads = downloads + 1, last_download = ? WHERE sha1 = ?",
                                     (time.time(), sha1))
