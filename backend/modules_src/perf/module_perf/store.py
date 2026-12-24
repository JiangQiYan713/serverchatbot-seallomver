"""perf.db: one row per server and sample (JSON of the measured values)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS perf_samples (server_id TEXT NOT NULL, at REAL NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS perf_samples_server_at ON perf_samples (server_id, at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class PerfStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.execute("PRAGMA journal_mode=WAL")
        with self._connection:
            self._connection.executescript(SCHEMA)

    def close(self) -> None:
        self._connection.close()

    def migrated(self) -> bool:
        return self._connection.execute("SELECT 1 FROM meta WHERE key = 'migrated'").fetchone() is not None

    def copy_legacy(self, rows: list[dict[str, Any]]) -> int:
        """Once: the samples module_MCwebsite kept before 2.12.0-beta.1 (its table stays where it is)."""
        with self._connection:
            self._connection.executemany(
                "INSERT INTO perf_samples (server_id, at, data) VALUES (?, ?, ?)",
                [(str(r["server_id"]), float(r["at"]), str(r["data"])) for r in rows
                 if r.get("server_id") is not None and r.get("at") is not None and r.get("data") is not None])
            self._connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated', ?)", (str(len(rows)),))
        return len(rows)

    def add(self, server_id: str, at: float, data: dict[str, Any]) -> None:
        with self._connection:
            self._connection.execute("INSERT INTO perf_samples (server_id, at, data) VALUES (?, ?, ?)",
                                     (server_id, at, json.dumps(data, separators=(",", ":"))))

    def samples(self, server_id: str, since: float) -> list[tuple[float, dict[str, Any]]]:
        rows = self._connection.execute(
            "SELECT at, data FROM perf_samples WHERE server_id = ? AND at >= ? ORDER BY at", (server_id, since)).fetchall()
        result = []
        for at, raw in rows:
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            if isinstance(data, dict):
                result.append((float(at), data))
        return result

    def servers(self) -> dict[str, float]:
        """Servers with samples → time of the last one."""
        return {row[0]: float(row[1]) for row in
                self._connection.execute("SELECT server_id, MAX(at) FROM perf_samples GROUP BY server_id")}

    def purge(self, before: float) -> int:
        with self._connection:
            return self._connection.execute("DELETE FROM perf_samples WHERE at < ?", (before,)).rowcount
