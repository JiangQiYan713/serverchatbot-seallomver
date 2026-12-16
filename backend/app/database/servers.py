"""Registered Minecraft servers, their tokens and the admin audit log."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .models import AuditEntry, Server


class ServerStore:
    """Registered Minecraft servers, their tokens and the admin audit log."""

    def save_server(
        self,
        server_id: str,
        display_name: str,
        token_hash: str,
        relay_group: str,
        enabled: bool = True,
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO servers(
                server_id, display_name, configured_name, token_hash,
                enabled, relay_group
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(server_id) DO UPDATE SET
                display_name = excluded.display_name,
                configured_name = excluded.configured_name,
                token_hash = excluded.token_hash,
                enabled = excluded.enabled,
                relay_group = excluded.relay_group,
                revision = servers.revision + 1
            """,
            (
                server_id, display_name, display_name, token_hash,
                int(enabled), relay_group,
            ),
        )
        self._connection.commit()

    def get_server(self, server_id: str) -> Server | None:
        row = self._connection.execute(
            """
            SELECT *, COALESCE(
                NULLIF(display_name_override, ''),
                NULLIF(configured_name, ''),
                display_name
            ) AS effective_name,
            COALESCE(game_port_override, configured_port) AS effective_port
            FROM servers WHERE server_id = ?
            """,
            (server_id,),
        ).fetchone()
        return self._server(row)

    def all_servers(self) -> list[Server]:
        rows = self._connection.execute(
            """
            SELECT *, COALESCE(
                NULLIF(display_name_override, ''),
                NULLIF(configured_name, ''),
                display_name
            ) AS effective_name,
            COALESCE(game_port_override, configured_port) AS effective_port
            FROM servers ORDER BY server_id COLLATE NOCASE
            """
        ).fetchall()
        return [self._server(row) for row in rows if row is not None]

    def set_server_enabled(self, server_id: str, enabled: bool) -> bool:
        cursor = self._connection.execute(
            "UPDATE servers SET enabled = ? WHERE server_id = ?",
            (int(enabled), server_id),
        )
        self._connection.commit()
        return cursor.rowcount > 0

    def delete_server(self, server_id: str) -> bool:
        """Removes the registration (2.6.1); bindings and the audit log stay."""
        cursor = self._connection.execute("DELETE FROM servers WHERE server_id = ?", (server_id,))
        self._connection.commit()
        return cursor.rowcount > 0

    def rotate_server_token(self, server_id: str, token_hash: str) -> bool:
        cursor = self._connection.execute(
            """
            UPDATE servers SET token_hash = ?, revision = revision + 1
            WHERE server_id = ?
            """,
            (token_hash, server_id),
        )
        self._connection.commit()
        return cursor.rowcount > 0

    def update_server_hello(
        self, server_id: str, configured_name: str, configured_port: int | None
    ) -> None:
        self._connection.execute(
            """
            UPDATE servers
            SET configured_name = ?, configured_port = ?,
                revision = revision + CASE
                    WHEN configured_name <> ?
                      OR configured_port IS NOT ? THEN 1 ELSE 0 END
            WHERE server_id = ?
            """,
            (
                configured_name,
                configured_port,
                configured_name,
                configured_port,
                server_id,
            ),
        )
        self._connection.commit()

    def admin_update_server(
        self,
        server_id: str,
        field: str,
        value: str | int | bool | None,
        actor_matrix_id: str,
        matrix_event_id: str,
        action: str,
    ) -> bool:
        allowed = {
            "display_name_override",
            "game_port_override",
            "relay_group",
            "enabled",
        }
        if field not in allowed:
            raise ValueError(f"unsupported server field: {field}")
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                f"SELECT {field} AS value FROM servers WHERE server_id = ?",
                (server_id,),
            ).fetchone()
            if row is None:
                self._connection.rollback()
                return False
            old_value = None if row["value"] is None else str(row["value"])
            stored_value = int(value) if isinstance(value, bool) else value
            self._connection.execute(
                f"""
                UPDATE servers SET {field} = ?, revision = revision + 1
                WHERE server_id = ?
                """,
                (stored_value, server_id),
            )
            self._connection.execute(
                """
                INSERT INTO server_admin_audit(
                    matrix_event_id, actor_matrix_id, server_id, action,
                    old_value, new_value, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    matrix_event_id,
                    actor_matrix_id,
                    server_id,
                    action,
                    old_value,
                    None if stored_value is None else str(stored_value),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            self._connection.commit()
            return True
        except sqlite3.IntegrityError:
            self._connection.rollback()
            return True
        except Exception:
            self._connection.rollback()
            raise

    def recent_audit(
        self, server_id: str | None = None, limit: int = 10
    ) -> list[AuditEntry]:
        if server_id:
            rows = self._connection.execute(
                """
                SELECT actor_matrix_id, server_id, action, old_value,
                       new_value, created_at
                FROM server_admin_audit WHERE server_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (server_id, limit),
            ).fetchall()
        else:
            rows = self._connection.execute(
                """
                SELECT actor_matrix_id, server_id, action, old_value,
                       new_value, created_at
                FROM server_admin_audit ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            AuditEntry(
                actor_matrix_id=str(row["actor_matrix_id"]),
                server_id=str(row["server_id"]),
                action=str(row["action"]),
                old_value=str(row["old_value"]) if row["old_value"] else None,
                new_value=str(row["new_value"]) if row["new_value"] else None,
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def touch_server(self, server_id: str) -> None:
        self._connection.execute(
            "UPDATE servers SET last_seen = ? WHERE server_id = ?",
            (datetime.now(timezone.utc).isoformat(), server_id),
        )
        self._connection.commit()
