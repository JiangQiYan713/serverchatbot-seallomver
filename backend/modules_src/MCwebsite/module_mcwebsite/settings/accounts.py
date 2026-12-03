"""Per-account widget settings and custom CSS."""
from __future__ import annotations

import json
import sqlite3
import time
from typing import Any


class AccountStore:
    """Per-account widget settings and custom CSS."""

    def _account(self, name: str) -> sqlite3.Row | None:
        return self._connection.execute(
            "SELECT * FROM accounts WHERE name_key = ?", (name.casefold(),)
        ).fetchone()

    def settings(self, name: str) -> dict[str, Any]:
        row = self._account(name)
        if row is None:
            return {}
        try:
            value = json.loads(row["settings"])
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def css(self, name: str) -> str:
        row = self._account(name)
        return str(row["css"]) if row is not None else ""

    def _upsert(self, name: str, column: str, value: str) -> None:
        assert column in {"settings", "css"}
        with self._connection:
            self._connection.execute(
                f"""INSERT INTO accounts (name_key, {column}, updated) VALUES (?, ?, ?)
                    ON CONFLICT(name_key) DO UPDATE SET {column} = excluded.{column},
                    updated = excluded.updated""",
                (name.casefold(), value, time.time()),
            )

    def save_settings(self, name: str, settings: dict[str, Any]) -> None:
        self._upsert(name, "settings", json.dumps(settings, ensure_ascii=False, separators=(",", ":")))

    def save_css(self, name: str, css: str) -> None:
        self._upsert(name, "css", css)
