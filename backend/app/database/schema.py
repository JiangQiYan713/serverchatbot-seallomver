"""Creates and upgrades the SQLite schema."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


class SchemaMigrations:
    """Creates and upgrades the SQLite schema."""

    def _migrate(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS servers (
                server_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                configured_name TEXT NOT NULL DEFAULT '',
                display_name_override TEXT,
                configured_port INTEGER,
                game_port_override INTEGER,
                token_hash TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                relay_group TEXT NOT NULL,
                last_seen TEXT,
                revision INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS server_admin_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                matrix_event_id TEXT NOT NULL UNIQUE,
                actor_matrix_id TEXT NOT NULL,
                server_id TEXT NOT NULL,
                action TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS matrix_admins (
                matrix_id TEXT PRIMARY KEY,
                role TEXT NOT NULL CHECK(role IN ('owner', 'admin')),
                added_by TEXT NOT NULL,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS matrix_admin_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                matrix_event_id TEXT NOT NULL UNIQUE,
                actor_matrix_id TEXT NOT NULL,
                target_matrix_id TEXT NOT NULL,
                action TEXT NOT NULL,
                old_role TEXT,
                new_role TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS processed_events (
                source TEXT NOT NULL,
                event_id TEXT NOT NULL,
                processed_at TEXT NOT NULL,
                PRIMARY KEY (source, event_id)
            );
            CREATE TABLE IF NOT EXISTS player_avatars (
                player_id TEXT PRIMARY KEY COLLATE NOCASE,
                mojang_uuid TEXT,
                texture_hash TEXT,
                local_path TEXT,
                mxc_uri TEXT,
                refresh_failed INTEGER NOT NULL DEFAULT 0,
                last_attempt TEXT,
                last_success TEXT
            );
            CREATE TABLE IF NOT EXISTS reconnect_mutes (
                server_id TEXT NOT NULL,
                player_id TEXT NOT NULL COLLATE NOCASE,
                muted_at TEXT NOT NULL,
                last_event_at TEXT NOT NULL,
                PRIMARY KEY (server_id, player_id)
            );
            """
        )
        server_columns = {
            str(row["name"])
            for row in self._connection.execute("PRAGMA table_info(servers)")
        }
        additions = {
            "configured_name": "TEXT NOT NULL DEFAULT ''",
            "display_name_override": "TEXT",
            "configured_port": "INTEGER",
            "game_port_override": "INTEGER",
            "revision": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, declaration in additions.items():
            if name not in server_columns:
                self._connection.execute(
                    f"ALTER TABLE servers ADD COLUMN {name} {declaration}"
                )
        avatar_columns = {
            str(row["name"])
            for row in self._connection.execute("PRAGMA table_info(player_avatars)")
        }
        if avatar_columns and "source" not in avatar_columns:
            self._connection.execute(
                "ALTER TABLE player_avatars ADD COLUMN source TEXT NOT NULL DEFAULT 'mojang'"
            )
        reconnect_columns = {
            str(row["name"])
            for row in self._connection.execute(
                "PRAGMA table_info(reconnect_mutes)"
            )
        }
        if reconnect_columns and "last_event_at" not in reconnect_columns:
            self._connection.execute(
                "ALTER TABLE reconnect_mutes ADD COLUMN last_event_at TEXT"
            )
            self._connection.execute(
                "UPDATE reconnect_mutes SET last_event_at = muted_at "
                "WHERE last_event_at IS NULL"
            )
        columns = {
            str(row["name"])
            for row in self._connection.execute("PRAGMA table_info(bindings)")
        }
        if columns and "scope_id" not in columns:
            self._connection.executescript(
                """
                ALTER TABLE bindings RENAME TO bindings_v1;
                CREATE TABLE bindings (
                    matrix_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    player_id TEXT NOT NULL COLLATE NOCASE,
                    player_uuid TEXT,
                    bound_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (scope_id, player_id)
                );
                INSERT INTO bindings(
                    matrix_id, server_id, scope_id, player_id, player_uuid,
                    bound_at, updated_at
                )
                SELECT matrix_id, '*', '*', player_id, player_uuid,
                       bound_at, updated_at
                FROM bindings_v1;
                DROP TABLE bindings_v1;
                """
            )
        elif not columns:
            self._connection.execute(
                """
                CREATE TABLE bindings (
                    matrix_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    player_id TEXT NOT NULL COLLATE NOCASE,
                    player_uuid TEXT,
                    bound_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (scope_id, player_id)
                )
                """
            )
        table_sql = self._connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'bindings'"
        ).fetchone()
        if table_sql is not None and "PRIMARY KEY (matrix_id, scope_id)" in str(table_sql[0]):
            # 1.0: one Matrix account may bind several Minecraft names; a
            # Minecraft name still belongs to exactly one Matrix account.
            self._connection.executescript(
                """
                DROP INDEX IF EXISTS bindings_scope_uuid_unique;
                ALTER TABLE bindings RENAME TO bindings_v2;
                CREATE TABLE bindings (
                    matrix_id TEXT NOT NULL,
                    server_id TEXT NOT NULL,
                    scope_id TEXT NOT NULL,
                    player_id TEXT NOT NULL COLLATE NOCASE,
                    player_uuid TEXT,
                    bound_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (scope_id, player_id)
                );
                INSERT INTO bindings(
                    matrix_id, server_id, scope_id, player_id, player_uuid,
                    bound_at, updated_at
                )
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid,
                       bound_at, updated_at
                FROM bindings_v2;
                DROP TABLE bindings_v2;
                """
            )
        self._connection.execute(
            """
            CREATE INDEX IF NOT EXISTS bindings_matrix ON bindings(matrix_id)
            """
        )
        self._connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS bindings_scope_uuid_unique
            ON bindings(scope_id, player_uuid)
            WHERE player_uuid IS NOT NULL AND player_uuid <> ''
            """
        )
        cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        self._connection.execute(
            "DELETE FROM processed_events WHERE processed_at < ?", (cutoff,)
        )
        self._connection.commit()
