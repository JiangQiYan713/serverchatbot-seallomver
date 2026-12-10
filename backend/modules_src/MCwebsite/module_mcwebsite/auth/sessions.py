"""Login sessions (cookie token hashes, roles)."""
from __future__ import annotations

import json
import secrets
import time

from ..core.records import Session, _hash

OWNER_TOKEN_SECONDS = 600


class SessionStore:
    """Login sessions (cookie token hashes, roles), owner IDs and owner
    elevation tokens."""

    TABLES = """
    CREATE TABLE IF NOT EXISTS owner_ids (
        name_key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        added REAL NOT NULL,
        added_by TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS owner_tokens (
        token_hash TEXT PRIMARY KEY,
        created REAL NOT NULL,
        expires REAL NOT NULL,
        used_by TEXT NOT NULL DEFAULT '',
        used_at REAL NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS site_flags (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """
    COLUMNS = (
        ("sessions", "ops", "TEXT NOT NULL DEFAULT '[]'"),
        ("sessions", "elevated", "INTEGER NOT NULL DEFAULT 0"),
    )

    def create_session(self, name: str, uuid: str, role: str, hours: float, ip: str,
                       ops: frozenset[str] | set[str] = frozenset()) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._connection:
            self._connection.execute(
                "INSERT INTO sessions (token_hash, name, uuid, role, created, expires, last_seen, role_checked, ip, "
                "ops, elevated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
                (_hash(token), name, uuid, role, now, now + hours * 3600, now, now, ip, json.dumps(sorted(ops))),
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
        return Session.from_row(row)

    def session_by_hash(self, token_hash: str) -> Session | None:
        row = self._connection.execute(
            "SELECT * FROM sessions WHERE token_hash = ? AND expires > ?", (token_hash, time.time())
        ).fetchone()
        if row is None:
            return None
        return Session.from_row(row)

    def recent_sessions(self, ip: str, role: str, seconds: float) -> int:
        row = self._connection.execute(
            "SELECT COUNT(*) FROM sessions WHERE ip = ? AND role = ? AND created >= ?",
            (ip, role, time.time() - seconds),
        ).fetchone()
        return int(row[0])

    def set_role(self, session: Session, role: str, ops: frozenset[str] | set[str] | None = None,
                 elevated: bool | None = None) -> None:
        with self._connection:
            self._connection.execute(
                "UPDATE sessions SET role = ?, role_checked = ?, ops = COALESCE(?, ops), "
                "elevated = COALESCE(?, elevated) WHERE token_hash = ?",
                (role, time.time(), None if ops is None else json.dumps(sorted(ops)),
                 None if elevated is None else int(elevated), session.token_hash),
            )

    def drop_elevation(self, name_key: str) -> int:
        """An owner ID was removed: its sessions lose owner rights at once."""
        with self._connection:
            cursor = self._connection.execute(
                "UPDATE sessions SET elevated = 0, role_checked = 0 WHERE name = ? COLLATE NOCASE AND elevated = 1",
                (name_key,))
        return cursor.rowcount

    # ------------------------------------------------------------ owner IDs and tokens

    def owner_ids(self) -> list[dict]:
        rows = self._connection.execute("SELECT * FROM owner_ids ORDER BY name_key").fetchall()
        return [dict(row) for row in rows]

    def owner_keys(self) -> frozenset[str]:
        return frozenset(row[0] for row in self._connection.execute("SELECT name_key FROM owner_ids"))

    def add_owner_id(self, name: str, by: str = "") -> bool:
        with self._connection:
            cursor = self._connection.execute(
                "INSERT OR IGNORE INTO owner_ids VALUES (?, ?, ?, ?)", (name.casefold(), name, time.time(), by))
        return cursor.rowcount > 0

    def remove_owner_id(self, name: str) -> bool:
        with self._connection:
            cursor = self._connection.execute("DELETE FROM owner_ids WHERE name_key = ?", (name.casefold(),))
        return cursor.rowcount > 0

    def site_flag(self, key: str) -> str | None:
        row = self._connection.execute("SELECT value FROM site_flags WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def set_site_flag(self, key: str, value: str) -> None:
        with self._connection:
            self._connection.execute("INSERT OR REPLACE INTO site_flags VALUES (?, ?)", (key, value))

    def create_owner_token(self) -> tuple[str, float]:
        """A one-time elevation token, valid for 10 minutes (then deleted)."""
        self.purge_owner_tokens()
        token = "owner-" + secrets.token_urlsafe(18)
        now = time.time()
        with self._connection:
            self._connection.execute("INSERT INTO owner_tokens VALUES (?, ?, ?, '', 0)",
                                     (_hash(token), now, now + OWNER_TOKEN_SECONDS))
        return token, now + OWNER_TOKEN_SECONDS

    def owner_tokens(self) -> list[dict]:
        self.purge_owner_tokens()
        rows = self._connection.execute("SELECT * FROM owner_tokens ORDER BY created").fetchall()
        return [dict(row) for row in rows]

    def use_owner_token(self, token: str, name: str) -> bool:
        """Marks an unused, unexpired token used by ``name``; False if there is none."""
        self.purge_owner_tokens()
        with self._connection:
            cursor = self._connection.execute(
                "UPDATE owner_tokens SET used_by = ?, used_at = ? WHERE token_hash = ? AND used_by = '' "
                "AND expires > ?", (name, time.time(), _hash(token.strip()), time.time()))
        return cursor.rowcount == 1

    def purge_owner_tokens(self) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM owner_tokens WHERE expires <= ?", (time.time(),))

    def delete_session(self, session: Session) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM sessions WHERE token_hash = ?", (session.token_hash,))

    def purge(self, keep_events_days: int = 30) -> None:
        now = time.time()
        self.purge_owner_tokens()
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
            "SELECT token_hash, role, created, expires, last_seen, ip, elevated FROM sessions "
            "WHERE name = ? COLLATE NOCASE AND expires > ? ORDER BY last_seen DESC", (name, time.time())
        ).fetchall()
        return [dict(row) for row in rows]

    def delete_session_hash(self, name: str, token_hash: str) -> bool:
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM sessions WHERE name = ? COLLATE NOCASE AND token_hash = ?", (name, token_hash)
            )
        return cursor.rowcount > 0
