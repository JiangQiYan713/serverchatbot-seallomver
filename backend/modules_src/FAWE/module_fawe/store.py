"""fawe.db (the module's data folder): the website's upload quotas, what the plugin last said about a player's
permissions (for when they are offline) and the security alerts for OPs / owners."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quotas (
    name_key TEXT PRIMARY KEY, name TEXT NOT NULL, size_kb INTEGER NOT NULL, files INTEGER NOT NULL,
    updated REAL NOT NULL, updated_by TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS access (
    server TEXT NOT NULL, name_key TEXT NOT NULL, owner TEXT NOT NULL, data TEXT NOT NULL, at REAL NOT NULL,
    PRIMARY KEY (server, name_key));
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, server TEXT NOT NULL, player TEXT NOT NULL,
    kind TEXT NOT NULL, detail TEXT NOT NULL, ip TEXT NOT NULL DEFAULT '', seen INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS alerts_server ON alerts(server, at);
"""

# the website's default quota per player and library (-1 = only FAWE's own limit)
DEFAULT_SIZE_KB = 20_000
DEFAULT_FILES = 50
MAX_ALERTS = 2000


class FaweStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    # ------------------------------------------------------------ settings

    def setting(self, key: str, default: Any) -> Any:
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value)))
        self.db.commit()

    def default_quota(self) -> dict[str, int]:
        return {"sizeKb": int(self.setting("default_size_kb", DEFAULT_SIZE_KB)),
                "files": int(self.setting("default_files", DEFAULT_FILES))}

    def set_default_quota(self, size_kb: int, files: int) -> None:
        self.set_setting("default_size_kb", size_kb)
        self.set_setting("default_files", files)

    # ------------------------------------------------------------ per-player quotas

    def quotas(self) -> list[dict[str, Any]]:
        rows = self.db.execute("SELECT * FROM quotas ORDER BY name_key").fetchall()
        return [{"name": r["name"], "sizeKb": r["size_kb"], "files": r["files"], "updated": r["updated"],
                 "updatedBy": r["updated_by"]} for r in rows]

    def quota(self, name: str) -> dict[str, int]:
        """The website's quota for a player: their own line, else the default."""
        row = self.db.execute("SELECT size_kb, files FROM quotas WHERE name_key = ?", (name.casefold(),)).fetchone()
        return {"sizeKb": row["size_kb"], "files": row["files"]} if row else self.default_quota()

    def set_quota(self, name: str, size_kb: int, files: int, actor: str) -> None:
        self.db.execute(
            "INSERT INTO quotas (name_key, name, size_kb, files, updated, updated_by) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(name_key) DO UPDATE SET name = excluded.name, size_kb = excluded.size_kb, files = excluded.files, "
            "updated = excluded.updated, updated_by = excluded.updated_by",
            (name.casefold(), name, size_kb, files, time.time(), actor))
        self.db.commit()

    def remove_quota(self, name: str) -> bool:
        cursor = self.db.execute("DELETE FROM quotas WHERE name_key = ?", (name.casefold(),))
        self.db.commit()
        return cursor.rowcount > 0

    # ------------------------------------------------------------ permissions seen while online

    def remember_access(self, server: str, name: str, owner: str, data: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO access (server, name_key, owner, data, at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(server, name_key) DO UPDATE SET owner = excluded.owner, data = excluded.data, at = excluded.at",
            (server, name.casefold(), owner, json.dumps(data), time.time()))
        self.db.commit()

    def access(self, server: str, name: str) -> dict[str, Any] | None:
        row = self.db.execute("SELECT * FROM access WHERE server = ? AND name_key = ?", (server, name.casefold())).fetchone()
        if row is None:
            return None
        return {"owner": row["owner"], "at": row["at"], **json.loads(row["data"])}

    # ------------------------------------------------------------ security alerts

    def alert(self, server: str, player: str, kind: str, detail: dict[str, Any], ip: str = "") -> int:
        cursor = self.db.execute("INSERT INTO alerts (at, server, player, kind, detail, ip) VALUES (?, ?, ?, ?, ?, ?)",
                                 (time.time(), server, player, kind, json.dumps(detail, ensure_ascii=False), ip))
        # keep the newest MAX_ALERTS
        self.db.execute("DELETE FROM alerts WHERE id <= (SELECT id FROM alerts ORDER BY id DESC LIMIT 1 OFFSET ?)",
                        (MAX_ALERTS,))
        self.db.commit()
        return int(cursor.lastrowid)

    def alerts(self, servers: set[str] | None, limit: int = 100) -> list[dict[str, Any]]:
        """Newest first; servers None = all (owners)."""
        rows = self.db.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT 5000").fetchall()
        result = []
        for row in rows:
            if servers is not None and row["server"] not in servers:
                continue
            result.append({"id": row["id"], "at": row["at"], "server": row["server"], "player": row["player"],
                           "kind": row["kind"], "detail": json.loads(row["detail"]), "ip": row["ip"],
                           "seen": bool(row["seen"])})
            if len(result) >= limit:
                break
        return result

    def alert_server(self, alert_id: int) -> str | None:
        row = self.db.execute("SELECT server FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return row["server"] if row else None

    def mark_seen(self, alert_id: int) -> None:
        self.db.execute("UPDATE alerts SET seen = 1 WHERE id = ?", (alert_id,))
        self.db.commit()

    def delete_alert(self, alert_id: int) -> None:
        self.db.execute("DELETE FROM alerts WHERE id = ?", (alert_id,))
        self.db.commit()
