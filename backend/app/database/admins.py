"""Matrix administrators (#admin)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .models import MatrixAdmin


class AdminStore:
    """Matrix administrators (#admin)."""

    def get_matrix_admin(self, matrix_id: str) -> MatrixAdmin | None:
        row = self._connection.execute(
            """
            SELECT matrix_id, role, added_by, added_at, updated_at
            FROM matrix_admins WHERE matrix_id = ?
            """,
            (matrix_id,),
        ).fetchone()
        return self._matrix_admin(row)

    def all_matrix_admins(self) -> list[MatrixAdmin]:
        rows = self._connection.execute(
            """
            SELECT matrix_id, role, added_by, added_at, updated_at
            FROM matrix_admins
            ORDER BY CASE role WHEN 'owner' THEN 0 ELSE 1 END,
                     matrix_id COLLATE NOCASE
            """
        ).fetchall()
        return [self._matrix_admin(row) for row in rows if row is not None]

    def set_matrix_admin(
        self,
        matrix_id: str,
        role: str,
        actor_matrix_id: str,
        audit_event_id: str,
    ) -> bool:
        if role not in {"owner", "admin"}:
            raise ValueError("role must be owner or admin")
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT role FROM matrix_admins WHERE matrix_id = ?",
                (matrix_id,),
            ).fetchone()
            old_role = str(row["role"]) if row else None
            admin_count = self._connection.execute(
                "SELECT COUNT(*) FROM matrix_admins"
            ).fetchone()[0]
            if admin_count == 0 and role != "owner":
                self._connection.rollback()
                raise ValueError("the first administrator must be an owner")
            if old_role == "owner" and role != "owner":
                owners = self._connection.execute(
                    "SELECT COUNT(*) FROM matrix_admins WHERE role = 'owner'"
                ).fetchone()[0]
                if owners <= 1:
                    self._connection.rollback()
                    raise ValueError("cannot demote the last owner")
            self._connection.execute(
                """
                INSERT INTO matrix_admins(
                    matrix_id, role, added_by, added_at, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(matrix_id) DO UPDATE SET
                    role = excluded.role,
                    updated_at = excluded.updated_at
                """,
                (matrix_id, role, actor_matrix_id, now, now),
            )
            self._connection.execute(
                """
                INSERT INTO matrix_admin_audit(
                    matrix_event_id, actor_matrix_id, target_matrix_id,
                    action, old_role, new_role, created_at
                ) VALUES (?, ?, ?, 'set-admin', ?, ?, ?)
                """,
                (
                    audit_event_id,
                    actor_matrix_id,
                    matrix_id,
                    old_role,
                    role,
                    now,
                ),
            )
            self._connection.commit()
            return old_role != role
        except sqlite3.IntegrityError:
            self._connection.rollback()
            return False
        except Exception:
            self._connection.rollback()
            raise

    def remove_matrix_admin(
        self,
        matrix_id: str,
        actor_matrix_id: str,
        audit_event_id: str,
    ) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            row = self._connection.execute(
                "SELECT role FROM matrix_admins WHERE matrix_id = ?",
                (matrix_id,),
            ).fetchone()
            if row is None:
                self._connection.rollback()
                return False
            old_role = str(row["role"])
            if old_role == "owner":
                owners = self._connection.execute(
                    "SELECT COUNT(*) FROM matrix_admins WHERE role = 'owner'"
                ).fetchone()[0]
                if owners <= 1:
                    self._connection.rollback()
                    raise ValueError("cannot remove the last owner")
            self._connection.execute(
                "DELETE FROM matrix_admins WHERE matrix_id = ?", (matrix_id,)
            )
            self._connection.execute(
                """
                INSERT INTO matrix_admin_audit(
                    matrix_event_id, actor_matrix_id, target_matrix_id,
                    action, old_role, new_role, created_at
                ) VALUES (?, ?, ?, 'remove-admin', ?, NULL, ?)
                """,
                (audit_event_id, actor_matrix_id, matrix_id, old_role, now),
            )
            self._connection.commit()
            return True
        except sqlite3.IntegrityError:
            self._connection.rollback()
            return False
        except Exception:
            self._connection.rollback()
            raise
