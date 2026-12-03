"""Database: one SQLite connection; each table's queries live in a mixin next to this file."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .admins import AdminStore
from .avatars import AvatarStore
from .bindings import BindingStore
from .ledger import MessageLedger
from .models import Binding, MatrixAdmin, PlayerAvatar, Server
from .reconnect import ReconnectMuteStore
from .schema import SchemaMigrations
from .servers import ServerStore
from .settings import SettingStore


class Database(SchemaMigrations, AdminStore, ServerStore, BindingStore, ReconnectMuteStore, SettingStore, MessageLedger, AvatarStore):
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=NORMAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._migrate()

    def close(self) -> None:
        self._connection.close()

    @staticmethod
    def _server(row: sqlite3.Row | None) -> Server | None:
        if row is None:
            return None
        return Server(
            server_id=str(row["server_id"]),
            display_name=str(row["effective_name"]),
            configured_name=str(row["configured_name"] or row["display_name"]),
            display_name_override=(
                str(row["display_name_override"])
                if row["display_name_override"]
                else None
            ),
            game_port=int(row["effective_port"]) if row["effective_port"] else None,
            configured_port=(
                int(row["configured_port"])
                if row["configured_port"] is not None
                else None
            ),
            game_port_override=(
                int(row["game_port_override"])
                if row["game_port_override"] is not None
                else None
            ),
            token_hash=str(row["token_hash"]),
            enabled=bool(row["enabled"]),
            relay_group=str(row["relay_group"]),
            last_seen=str(row["last_seen"]) if row["last_seen"] else None,
            revision=int(row["revision"]),
        )

    @staticmethod
    def _binding(row: sqlite3.Row | None) -> Binding | None:
        if row is None:
            return None
        return Binding(
            matrix_id=str(row["matrix_id"]),
            server_id=str(row["server_id"]),
            scope_id=str(row["scope_id"]),
            player_id=str(row["player_id"]),
            player_uuid=str(row["player_uuid"]) if row["player_uuid"] else None,
        )

    @staticmethod
    def _matrix_admin(row: sqlite3.Row | None) -> MatrixAdmin | None:
        if row is None:
            return None
        return MatrixAdmin(
            matrix_id=str(row["matrix_id"]),
            role=str(row["role"]),
            added_by=str(row["added_by"]),
            added_at=str(row["added_at"]),
            updated_at=str(row["updated_at"]),
        )

    @staticmethod
    def _player_avatar(row: sqlite3.Row | None) -> PlayerAvatar | None:
        if row is None:
            return None
        return PlayerAvatar(
            player_id=str(row["player_id"]),
            mojang_uuid=(str(row["mojang_uuid"]) if row["mojang_uuid"] else None),
            texture_hash=(
                str(row["texture_hash"]) if row["texture_hash"] else None
            ),
            local_path=str(row["local_path"]) if row["local_path"] else None,
            mxc_uri=str(row["mxc_uri"]) if row["mxc_uri"] else None,
            refresh_failed=bool(row["refresh_failed"]),
            last_attempt=(
                str(row["last_attempt"]) if row["last_attempt"] else None
            ),
            last_success=(
                str(row["last_success"]) if row["last_success"] else None
            ),
            source=str(row["source"] or "mojang"),
        )
