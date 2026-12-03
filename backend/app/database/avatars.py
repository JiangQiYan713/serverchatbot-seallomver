"""Cached player avatars."""
from __future__ import annotations

from datetime import datetime, timezone

from .models import PlayerAvatar


class AvatarStore:
    """Cached player avatars."""

    def get_player_avatar(self, player_id: str) -> PlayerAvatar | None:
        row = self._connection.execute(
            """
            SELECT player_id, mojang_uuid, texture_hash, local_path, mxc_uri,
                   refresh_failed, last_attempt, last_success, source
            FROM player_avatars WHERE player_id = ? COLLATE NOCASE
            """,
            (player_id,),
        ).fetchone()
        return self._player_avatar(row)

    def all_player_avatars(self) -> list[PlayerAvatar]:
        rows = self._connection.execute(
            """
            SELECT player_id, mojang_uuid, texture_hash, local_path, mxc_uri,
                   refresh_failed, last_attempt, last_success, source
            FROM player_avatars ORDER BY player_id COLLATE NOCASE
            """
        ).fetchall()
        return [self._player_avatar(row) for row in rows if row is not None]

    def find_avatar_by_texture(self, texture_hash: str) -> PlayerAvatar | None:
        """Any player's uploaded avatar for this skin texture, for reuse."""
        row = self._connection.execute(
            """
            SELECT player_id, mojang_uuid, texture_hash, local_path, mxc_uri,
                   refresh_failed, last_attempt, last_success, source
            FROM player_avatars
            WHERE texture_hash = ? AND mxc_uri IS NOT NULL AND mxc_uri != ''
            LIMIT 1
            """,
            (texture_hash,),
        ).fetchone()
        return self._player_avatar(row)

    def save_player_avatar(
        self,
        player_id: str,
        mojang_uuid: str,
        texture_hash: str,
        local_path: str,
        mxc_uri: str,
        source: str = "mojang",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self._connection.execute(
            """
            INSERT INTO player_avatars(
                player_id, mojang_uuid, texture_hash, local_path, mxc_uri,
                refresh_failed, last_attempt, last_success, source
            ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
            ON CONFLICT(player_id) DO UPDATE SET
                player_id = excluded.player_id,
                mojang_uuid = excluded.mojang_uuid,
                texture_hash = excluded.texture_hash,
                local_path = excluded.local_path,
                mxc_uri = excluded.mxc_uri,
                refresh_failed = 0,
                last_attempt = excluded.last_attempt,
                last_success = excluded.last_success,
                source = excluded.source
            """,
            (
                player_id,
                mojang_uuid,
                texture_hash,
                local_path,
                mxc_uri,
                now,
                now,
                source,
            ),
        )
        self._connection.commit()

    def mark_player_avatar_failure(self, player_id: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self._connection.execute(
            """
            INSERT INTO player_avatars(
                player_id, refresh_failed, last_attempt
            ) VALUES (?, 1, ?)
            ON CONFLICT(player_id) DO UPDATE SET
                player_id = excluded.player_id,
                refresh_failed = 1,
                last_attempt = excluded.last_attempt
            """,
            (player_id, now),
        )
        self._connection.commit()
