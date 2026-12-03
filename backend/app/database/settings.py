"""Small key/value settings (Matrix session, sync token, flags)."""
from __future__ import annotations


class SettingStore:
    """Small key/value settings (Matrix session, sync token, flags)."""

    def get_setting(self, key: str) -> str | None:
        row = self._connection.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row else None

    def set_setting(self, key: str, value: str) -> None:
        self._connection.execute(
            """
            INSERT INTO settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        self._connection.commit()

    def delete_setting(self, key: str) -> None:
        self._connection.execute("DELETE FROM settings WHERE key = ?", (key,))
        self._connection.commit()
