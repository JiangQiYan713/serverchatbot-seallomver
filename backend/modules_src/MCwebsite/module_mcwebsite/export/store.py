"""Export jobs: one row per requested data package."""
from __future__ import annotations

import json
import time
from typing import Any

ACTIVE = ("queued", "running")


class ExportStore:
    """Data export jobs."""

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
