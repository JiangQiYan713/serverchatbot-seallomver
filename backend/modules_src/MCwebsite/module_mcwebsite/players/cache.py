"""Last values seen while a player was online (offline fallback)."""
from __future__ import annotations

import json
import time
from typing import Any


class PlayerCacheStore:
    """Last values seen while a player was online (offline fallback)."""

    def cache_player(self, name: str, data: dict[str, Any]) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO player_cache VALUES (?, ?, ?)",
                (name.casefold(), json.dumps(data, ensure_ascii=False), time.time()),
            )

    def cached_player(self, name: str) -> tuple[dict[str, Any], float] | None:
        row = self._connection.execute(
            "SELECT data, updated FROM player_cache WHERE name_key = ?", (name.casefold(),)
        ).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(row["data"])
        except ValueError:
            return None
        return (value, float(row["updated"])) if isinstance(value, dict) else None
