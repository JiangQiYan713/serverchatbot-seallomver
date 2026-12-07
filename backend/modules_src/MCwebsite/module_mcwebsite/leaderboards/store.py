"""Names OPs gave leaderboards on the website (override config and built-in names)."""
from __future__ import annotations


class LeaderboardStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS leaderboard_names (
        board_key TEXT PRIMARY KEY,
        label TEXT NOT NULL
    );
    """

    def leaderboard_names(self) -> dict[str, str]:
        rows = self._connection.execute("SELECT board_key, label FROM leaderboard_names").fetchall()
        return {row[0]: row[1] for row in rows}

    def set_leaderboard_name(self, board: str, label: str) -> None:
        with self._connection:
            if label:
                self._connection.execute(
                    "INSERT INTO leaderboard_names (board_key, label) VALUES (?, ?) "
                    "ON CONFLICT(board_key) DO UPDATE SET label = excluded.label", (board.casefold(), label))
            else:
                self._connection.execute("DELETE FROM leaderboard_names WHERE board_key = ?", (board.casefold(),))
