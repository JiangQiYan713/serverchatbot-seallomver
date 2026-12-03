"""Matrix account ⇄ game account bindings."""
from __future__ import annotations

from datetime import datetime, timezone

from .models import Binding, BindingConflict


class BindingStore:
    """Matrix account ⇄ game account bindings."""

    def get_bindings_by_matrix(self, matrix_id: str) -> list[Binding]:
        rows = self._connection.execute(
            """
            SELECT matrix_id, server_id, scope_id, player_id, player_uuid
            FROM bindings WHERE matrix_id = ? ORDER BY server_id COLLATE NOCASE
            """,
            (matrix_id,),
        ).fetchall()
        return [self._binding(row) for row in rows if row is not None]

    def get_binding_by_matrix(
        self, matrix_id: str, server_id: str | None = None
    ) -> Binding | None:
        if server_id is None:
            row = self._connection.execute(
                """
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid
                FROM bindings WHERE matrix_id = ?
                ORDER BY CASE WHEN scope_id = '*' THEN 0 ELSE 1 END, bound_at, server_id
                LIMIT 1
                """,
                (matrix_id,),
            ).fetchone()
        else:
            row = self._connection.execute(
                """
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid
                FROM bindings
                WHERE matrix_id = ? AND scope_id IN (?, '*')
                ORDER BY CASE WHEN scope_id = ? THEN 0 ELSE 1 END, bound_at
                LIMIT 1
                """,
                (matrix_id, server_id, server_id),
            ).fetchone()
        return self._binding(row)

    def get_binding_by_player(
        self, player_id: str, server_id: str | None = None
    ) -> Binding | None:
        if server_id is None:
            rows = self._connection.execute(
                """
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid
                FROM bindings WHERE player_id = ? COLLATE NOCASE
                """,
                (player_id,),
            ).fetchall()
            matrix_ids = {str(row["matrix_id"]) for row in rows}
            row = rows[0] if len(matrix_ids) == 1 and rows else None
        else:
            row = self._connection.execute(
                """
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid
                FROM bindings
                WHERE player_id = ? COLLATE NOCASE AND scope_id IN (?, '*')
                ORDER BY CASE WHEN scope_id = ? THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (player_id, server_id, server_id),
            ).fetchone()
        return self._binding(row)

    def all_bindings(self) -> list[Binding]:
        rows = self._connection.execute(
            """
            SELECT matrix_id, server_id, scope_id, player_id, player_uuid
            FROM bindings
            """
        ).fetchall()
        return [self._binding(row) for row in rows if row is not None]

    def save_binding(
        self,
        matrix_id: str,
        server_id: str,
        player_id: str,
        player_uuid: str | None,
        binding_mode: str,
        replace_existing: bool = False,
    ) -> Binding | None:
        """Binds a Minecraft name to a Matrix account. A Matrix account may
        hold several names; a name belongs to one account. Raises
        :class:`BindingConflict` when the name (or UUID) is bound to another
        account, unless ``replace_existing`` (admin binding). Returns the
        binding that was replaced, if any."""
        scope_id = "*" if binding_mode == "online_uuid" else server_id
        normalized_uuid = player_uuid or None
        if binding_mode == "online_uuid" and normalized_uuid is None:
            raise ValueError("online_uuid binding requires player UUID")
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            rows = self._connection.execute(
                """
                SELECT matrix_id, server_id, scope_id, player_id, player_uuid
                FROM bindings
                WHERE scope_id = ?
                  AND (player_id = ? COLLATE NOCASE
                       OR (? IS NOT NULL AND player_uuid = ?))
                """,
                (scope_id, player_id, normalized_uuid, normalized_uuid),
            ).fetchall()
            existing = [self._binding(row) for row in rows]
            others = [item for item in existing if item is not None and item.matrix_id != matrix_id]
            if others and not replace_existing:
                raise BindingConflict(others[0])
            self._connection.execute(
                """
                DELETE FROM bindings
                WHERE scope_id = ?
                  AND (player_id = ? COLLATE NOCASE
                       OR (? IS NOT NULL AND player_uuid = ?))
                """,
                (scope_id, player_id, normalized_uuid, normalized_uuid),
            )
            self._connection.execute(
                """
                INSERT INTO bindings(
                    matrix_id, server_id, scope_id, player_id, player_uuid,
                    bound_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    matrix_id, server_id, scope_id, player_id, normalized_uuid,
                    now, now,
                ),
            )
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise
        return others[0] if others else (existing[0] if existing else None)

    def delete_binding(
        self, scope_id: str, player_id: str, player_uuid: str | None = None
    ) -> Binding | None:
        """Removes the binding of one Minecraft name; returns it, or None."""
        row = self._connection.execute(
            """
            SELECT matrix_id, server_id, scope_id, player_id, player_uuid
            FROM bindings
            WHERE scope_id = ?
              AND (player_id = ? COLLATE NOCASE
                   OR (? IS NOT NULL AND player_uuid = ?))
            LIMIT 1
            """,
            (scope_id, player_id, player_uuid, player_uuid),
        ).fetchone()
        binding = self._binding(row)
        if binding is None:
            return None
        self._connection.execute(
            "DELETE FROM bindings WHERE scope_id = ? AND player_id = ? COLLATE NOCASE",
            (binding.scope_id, binding.player_id),
        )
        self._connection.commit()
        return binding
