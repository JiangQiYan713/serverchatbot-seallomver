"""Login sessions (cookie token hashes, roles)."""
from __future__ import annotations

import secrets
import time

from ..core.records import Session, _hash


class SessionStore:
    """Login sessions (cookie token hashes, roles)."""

    def create_session(self, name: str, uuid: str, role: str, hours: float, ip: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._connection:
            self._connection.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (_hash(token), name, uuid, role, now, now + hours * 3600, now, now, ip),
            )
        return token

    def session(self, token: str | None) -> Session | None:
        if not token or len(token) > 200:
            return None
        now = time.time()
        row = self._connection.execute(
            "SELECT * FROM sessions WHERE token_hash = ? AND expires > ?", (_hash(token), now)
        ).fetchone()
        if row is None:
            return None
        if now - row["last_seen"] > 60:
            with self._connection:
                self._connection.execute(
                    "UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, row["token_hash"])
                )
        return Session(row["token_hash"], row["name"], row["uuid"], row["role"],
                       row["expires"], row["role_checked"])

    def session_by_hash(self, token_hash: str) -> Session | None:
        row = self._connection.execute(
            "SELECT * FROM sessions WHERE token_hash = ? AND expires > ?", (token_hash, time.time())
        ).fetchone()
        if row is None:
            return None
        return Session(row["token_hash"], row["name"], row["uuid"], row["role"],
                       row["expires"], row["role_checked"])

    def recent_sessions(self, ip: str, role: str, seconds: float) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM sessions WHERE ip = ? AND role = ? AND created >= ?",
            (ip, role, time.time() - seconds),
        ).fetchone()
        return int(row[0])

    def set_role(self, session: Session, role: str) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE sessions SET role = ?, role_checked = ? WHERE token_hash = ?",
                (role, time.time(), session.token_hash),
            )

    def delete_session(self, session: Session) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM sessions WHERE token_hash = ?", (session.token_hash,))

    def purge(self, keep_events_days: int = 30) -> None:
        now = time.time()
        with self._connection:
            self._connection.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            self._connection.execute(
                "DELETE FROM login_events WHERE at < ?", (now - keep_events_days * 86400,)
            )

    def session_counts(self) -> dict[str, int]:
        rows = self._connection.execute(
            "SELECT role, COUNT(*) AS n FROM sessions WHERE expires > ? GROUP BY role", (time.time(),)
        ).fetchall()
        return {row["role"]: int(row["n"]) for row in rows}

    def delete_sessions_for(self, name: str, keep_hash: str = "") -> int:
        """Logs an account out everywhere (after a password change), except
        the session with ``keep_hash``."""
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM sessions WHERE name = ? COLLATE NOCASE AND token_hash != ?", (name, keep_hash)
            )
        return cursor.rowcount

    def sessions_of(self, name: str) -> list[dict]:
        rows = self._connection.execute(
            "SELECT token_hash, role, created, expires, last_seen, ip FROM sessions "
            "WHERE name = ? COLLATE NOCASE AND expires > ? ORDER BY last_seen DESC", (name, time.time())
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_session_hash(self, name: str, token_hash: str) -> bool:
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM sessions WHERE name = ? COLLATE NOCASE AND token_hash = ?", (name, token_hash)
            )
        return cursor.rowcount > 0
