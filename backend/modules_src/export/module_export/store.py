"""export.db: one row per requested data package (website.db's export_jobs before module_MCwebsite 2.12.0-beta.1)."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

ACTIVE = ("queued", "running")


class ExportStore:
    """Data export jobs."""

    COLUMNS = ("id", "name_key", "name", "status", "progress", "step", "created", "started", "finished", "expires",
               "file", "size", "password_mode", "contents", "formats", "error")

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.executescript(self.TABLES)
            self._connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def close(self) -> None:
        self._connection.close()

    def migrated(self) -> bool:
        return self._connection.execute("SELECT 1 FROM meta WHERE key = 'migrated'").fetchone() is not None

    def copy_legacy(self, rows: list[dict[str, Any]]) -> int:
        """Once: module_MCwebsite's export_jobs (kept for the cooldowns and the player's list)."""
        marks = ", ".join("?" * len(self.COLUMNS))
        with self._connection:
            self._connection.executemany(
                f"INSERT OR IGNORE INTO export_jobs ({', '.join(self.COLUMNS)}) VALUES ({marks})",
                [tuple(r.get(c) for c in self.COLUMNS) for r in rows if r.get("id")])
            self._connection.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('migrated', ?)", (str(len(rows)),))
        return len(rows)

    TABLES = """
    CREATE TABLE IF NOT EXISTS export_jobs (
        id TEXT PRIMARY KEY,
        name_key TEXT NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL,
        progress REAL NOT NULL DEFAULT 0,
        step TEXT NOT NULL DEFAULT '',
        created REAL NOT NULL,
        started REAL,
        finished REAL,
        expires REAL,
        file TEXT NOT NULL DEFAULT '',
        size INTEGER NOT NULL DEFAULT 0,
        password_mode TEXT NOT NULL,
        contents TEXT NOT NULL DEFAULT '[]',
        formats TEXT NOT NULL DEFAULT '[]',
        error TEXT NOT NULL DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS export_owner ON export_jobs(name_key);
    """

    def create_export(self, job_id: str, name: str, mode: str, contents: list[str], formats: list[str]) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO export_jobs (id, name_key, name, status, created, password_mode, contents, formats) "
                "VALUES (?, ?, ?, 'queued', ?, ?, ?, ?)",
                (job_id, name.casefold(), name, time.time(), mode, json.dumps(contents), json.dumps(formats)),
            )

    def update_export(self, job_id: str, **fields: Any) -> None:
        allowed = {"status", "progress", "step", "started", "finished", "expires", "file", "size", "error"}
        assert set(fields) <= allowed
        sets = ", ".join(f"{key} = ?" for key in fields)
        with self._connection:
            self._connection.execute(f"UPDATE export_jobs SET {sets} WHERE id = ?", (*fields.values(), job_id))

    @staticmethod
    def _job(row: Any) -> dict[str, Any]:
        job = dict(row)
        job["contents"] = json.loads(job["contents"])
        job["formats"] = json.loads(job["formats"])
        return job

    def export_job(self, job_id: str) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT * FROM export_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._job(row) if row is not None else None

    def export_jobs(self, name: str) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT * FROM export_jobs WHERE name_key = ? ORDER BY created DESC LIMIT 20", (name.casefold(),)
        ).fetchall()
        return [self._job(row) for row in rows]

    def jobs_with_status(self, *statuses: str) -> list[dict[str, Any]]:
        marks = ",".join("?" * len(statuses))
        rows = self._connection.execute(
            f"SELECT * FROM export_jobs WHERE status IN ({marks}) ORDER BY created", statuses
        ).fetchall()
        return [self._job(row) for row in rows]

    def last_finished_export(self, name: str) -> float | None:
        row = self._connection.execute(
            "SELECT MAX(finished) FROM export_jobs WHERE name_key = ? AND status IN ('done', 'expired')",
            (name.casefold(),),
        ).fetchone()
        return float(row[0]) if row and row[0] else None

    def delete_export(self, job_id: str) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM export_jobs WHERE id = ?", (job_id,))
