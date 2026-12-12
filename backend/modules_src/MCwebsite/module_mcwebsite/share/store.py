"""Shared files and their tags.

Tag names are unique (case-insensitive) across the whole tree; a tag may
have a parent, so "客户端/电脑/java/PCL" is four tags, each the child of the
previous one. A file belongs to one tag and is stored under that tag's path.
"""
from __future__ import annotations

import time
from typing import Any


class TagConflict(ValueError):
    pass


class ShareStore:
    """Shared files and the tag tree."""

    TABLES = """
    CREATE TABLE IF NOT EXISTS share_tags (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        parent_id INTEGER REFERENCES share_tags(id),
        created REAL NOT NULL,
        created_by TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS share_files (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tag_id INTEGER NOT NULL REFERENCES share_tags(id),
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        version TEXT NOT NULL DEFAULT '',
        filename TEXT NOT NULL,
        ext TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        stored TEXT NOT NULL,
        uploader TEXT NOT NULL,
        uploaded REAL NOT NULL,
        downloads INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS share_files_tag ON share_files(tag_id);
    CREATE TABLE IF NOT EXISTS share_passes (
        name_key TEXT NOT NULL,
        file_id INTEGER NOT NULL,
        paid REAL NOT NULL,
        amount INTEGER NOT NULL,
        PRIMARY KEY (name_key, file_id)
    );
    """
    # 2.0: pinned files come first in every tag and in "全部文件" (time pinned; NULL = not pinned)
    COLUMNS = (("share_files", "pinned", "REAL"),)

    # ------------------------------------------------------------------ tags

    def share_tags(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT t.id, t.name, t.parent_id, (SELECT COUNT(*) FROM share_files f WHERE f.tag_id = t.id) AS files "
            "FROM share_tags t ORDER BY t.name COLLATE NOCASE"
        ).fetchall()
        return [dict(row) for row in rows]

    def tag_path(self, tag_id: int) -> list[str]:
        tags = {t["id"]: t for t in self.share_tags()}
        path: list[str] = []
        current = tags.get(tag_id)
        while current is not None and len(path) < 32:
            path.insert(0, current["name"])
            current = tags.get(current["parent_id"])
        return path

    def tag_descendants(self, tag_id: int) -> set[int]:
        children: dict[int | None, list[int]] = {}
        for tag in self.share_tags():
            children.setdefault(tag["parent_id"], []).append(tag["id"])
        result, pending = {tag_id}, [tag_id]
        while pending:
            for child in children.get(pending.pop(), []):
                if child not in result:
                    result.add(child)
                    pending.append(child)
        return result

    def ensure_tag_path(self, names: list[str], actor: str) -> int:
        """Finds or creates every tag of the path; a name that already
        exists under another parent is a conflict (names are unique)."""
        parent: int | None = None
        with self._connection:
            for name in names:
                row = self._connection.execute(
                    "SELECT id, parent_id FROM share_tags WHERE name = ?", (name,)
                ).fetchone()
                if row is None:
                    cursor = self._connection.execute(
                        "INSERT INTO share_tags (name, parent_id, created, created_by) VALUES (?, ?, ?, ?)",
                        (name, parent, time.time(), actor.casefold()),
                    )
                    parent = int(cursor.lastrowid or 0)
                    continue
                if row["parent_id"] != parent:
                    owner = "/".join(self.tag_path(row["parent_id"])) if row["parent_id"] else "顶层"
                    raise TagConflict(f"标签“{name}”已经存在（位于 {owner}），标签名必须唯一")
                parent = int(row["id"])
        assert parent is not None
        return parent

    def rename_tag(self, tag_id: int, name: str, old_prefix: str, new_prefix: str) -> None:
        """Renames a tag and moves the stored paths of every file under it
        (``old_prefix`` / ``new_prefix``: the tag's folder relative to share/).
        Raises TagConflict when the name is taken."""
        row = self._connection.execute("SELECT id FROM share_tags WHERE name = ? AND id != ?", (name, tag_id)).fetchone()
        if row is not None:
            raise TagConflict(f"标签“{name}”已经存在，标签名必须唯一")
        with self._connection:
            self._connection.execute("UPDATE share_tags SET name = ? WHERE id = ?", (name, tag_id))
            for file_id, stored in self._connection.execute("SELECT id, stored FROM share_files").fetchall():
                if stored.startswith(old_prefix + "/"):
                    self._connection.execute("UPDATE share_files SET stored = ? WHERE id = ?",
                                             (new_prefix + stored[len(old_prefix):], file_id))

    def pin_share_file(self, file_id: int, pinned: bool) -> None:
        with self._connection:
            self._connection.execute("UPDATE share_files SET pinned = ? WHERE id = ?",
                                     (time.time() if pinned else None, file_id))

    def delete_tag(self, tag_id: int) -> str:
        """'' when deleted, otherwise why not."""
        if self._connection.execute("SELECT 1 FROM share_tags WHERE parent_id = ?", (tag_id,)).fetchone():
            return "还有下级标签"
        if self._connection.execute("SELECT 1 FROM share_files WHERE tag_id = ?", (tag_id,)).fetchone():
            return "标签下还有文件"
        with self._connection:
            cursor = self._connection.execute("DELETE FROM share_tags WHERE id = ?", (tag_id,))
        return "" if cursor.rowcount else "没有这个标签"

    # ----------------------------------------------------------------- files

    def add_share_file(self, **fields: Any) -> int:
        keys = ("tag_id", "title", "description", "version", "filename", "ext", "size", "sha256", "stored",
                "uploader")
        with self._connection:
            cursor = self._connection.execute(
                f"INSERT INTO share_files ({', '.join(keys)}, uploaded) VALUES ({', '.join('?' * len(keys))}, ?)",
                (*(fields[key] for key in keys), time.time()),
            )
        return int(cursor.lastrowid or 0)

    def share_file(self, file_id: int) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM share_files WHERE id = ?", (file_id,)).fetchone()
        return dict(row) if row is not None else None

    def share_files(self) -> list[dict[str, Any]]:
        return [dict(row) for row in self._connection.execute("SELECT * FROM share_files").fetchall()]

    def update_share_file(self, file_id: int, **fields: Any) -> None:
        allowed = {"title", "description", "version", "tag_id", "stored", "filename"}
        assert set(fields) <= allowed
        sets = ", ".join(f"{key} = ?" for key in fields)
        with self._connection:
            self._connection.execute(f"UPDATE share_files SET {sets} WHERE id = ?", (*fields.values(), file_id))

    # ----------------------------------------------------------------- paid downloads

    def share_pass(self, name: str, file_id: int, since: float) -> bool:
        row = self._connection.execute("SELECT 1 FROM share_passes WHERE name_key = ? AND file_id = ? AND paid >= ?",
                                       (name.casefold(), file_id, since)).fetchone()
        return row is not None

    def share_passes(self, name: str, since: float) -> set[int]:
        return {int(r[0]) for r in self._connection.execute(
            "SELECT file_id FROM share_passes WHERE name_key = ? AND paid >= ?", (name.casefold(), since))}

    def add_share_pass(self, name: str, file_id: int, amount: int) -> None:
        with self._connection:
            self._connection.execute("INSERT OR REPLACE INTO share_passes VALUES (?, ?, ?, ?)",
                                     (name.casefold(), file_id, time.time(), amount))
            self._connection.execute("DELETE FROM share_passes WHERE paid < ?", (time.time() - 7 * 86400,))

    def count_download(self, file_id: int) -> None:
        with self._connection:
            self._connection.execute("UPDATE share_files SET downloads = downloads + 1 WHERE id = ?", (file_id,))

    def delete_share_file(self, file_id: int) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM share_files WHERE id = ?", (file_id,))
            self._connection.execute("DELETE FROM share_passes WHERE file_id = ?", (file_id,))
