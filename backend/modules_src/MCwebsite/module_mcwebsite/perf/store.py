"""perf_samples: one row per server and sample (JSON of the measured values)."""
from __future__ import annotations

import json
from typing import Any


class PerfStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS perf_samples (
        server_id TEXT NOT NULL,
        at REAL NOT NULL,
        data TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS perf_samples_server_at ON perf_samples (server_id, at);
    """

    def add_perf_sample(self, server_id: str, at: float, data: dict[str, Any]) -> None:
        with self._connection:
            self._connection.execute("INSERT INTO perf_samples (server_id, at, data) VALUES (?, ?, ?)",
                                     (server_id, at, json.dumps(data, separators=(",", ":"))))

    def perf_samples(self, server_id: str, since: float) -> list[tuple[float, dict[str, Any]]]:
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

    def perf_servers(self) -> dict[str, float]:
        """Servers with samples → time of the last one."""
        rows = self._connection.execute("SELECT server_id, MAX(at) FROM perf_samples GROUP BY server_id").fetchall()
        return {row[0]: float(row[1]) for row in rows}

    def purge_perf(self, before: float) -> int:
        with self._connection:
            return self._connection.execute("DELETE FROM perf_samples WHERE at < ?", (before,)).rowcount
