"""Processed message IDs (deduplication of plugin retries)."""
from __future__ import annotations

from datetime import datetime, timezone


class MessageLedger:
    """Processed message IDs (deduplication of plugin retries)."""

    def is_processed(self, source: str, event_id: str) -> bool:
        row = self._connection.execute(
            """
            SELECT 1 FROM processed_events
            WHERE source = ? AND event_id = ?
            """,
            (source, event_id),
        ).fetchone()
        return row is not None

    def mark_processed(self, source: str, event_id: str) -> None:
        self._connection.execute(
            """
            INSERT OR IGNORE INTO processed_events(source, event_id, processed_at)
            VALUES (?, ?, ?)
            """,
            (source, event_id, datetime.now(timezone.utc).isoformat()),
        )
        self._connection.commit()
