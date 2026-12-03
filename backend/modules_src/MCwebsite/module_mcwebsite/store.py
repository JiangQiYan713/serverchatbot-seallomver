"""website.db: sessions, per-account settings and CSS, login records, skin
library, last known placeholder values."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    uuid TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    last_seen REAL NOT NULL,
    role_checked REAL NOT NULL,
    ip TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS sessions_expires ON sessions(expires);
CREATE TABLE IF NOT EXISTS accounts (
    name_key TEXT PRIMARY KEY,
    settings TEXT NOT NULL DEFAULT '{}',
    css TEXT NOT NULL DEFAULT '',
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_events (
    at REAL NOT NULL,
    ip TEXT NOT NULL,
    account TEXT NOT NULL,
    ok INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS login_events_at ON login_events(at);
CREATE TABLE IF NOT EXISTS skins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name_key TEXT NOT NULL,
    label TEXT NOT NULL,
    variant TEXT NOT NULL,
    png BLOB NOT NULL,
    sha256 TEXT NOT NULL,
    created REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 0,
    texture_url TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS skins_owner ON skins(name_key);
CREATE TABLE IF NOT EXISTS skin_library (
    name_key TEXT PRIMARY KEY,
    initialized REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS player_cache (
    name_key TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    updated REAL NOT NULL
);
"""
VARIANTS = ("classic", "slim")
SKIN_FIELDS = "id, label, variant, sha256, created, active, texture_url"

ROLES = ("guest", "player", "op", "owner")


def rank(role: str) -> int:
    return ROLES.index(role) if role in ROLES else 0


@dataclass(frozen=True, slots=True)
class Session:
    token_hash: str
    name: str
    uuid: str
    role: str
    expires: float
    role_checked: float

    @property
    def guest(self) -> bool:
        return self.role == "guest"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class WebStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.executescript(SCHEMA)
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    # ---------------------------------------------------------------- sessions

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

    # ------------------------------------------------------------------ logins

    def record_login(self, ip: str, account: str, ok: bool) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO login_events VALUES (?, ?, ?, ?)",
                (time.time(), ip, account.casefold(), 1 if ok else 0),
            )

    def failures(self, *, ip: str | None = None, account: str | None = None, since: float) -> int:
        if ip is not None:
            sql, value = "ip = ?", ip
        else:
            sql, value = "account = ?", (account or "").casefold()
        row = self._connection.execute(
            f"SELECT COUNT(*) FROM login_events WHERE ok = 0 AND at >= ? AND {sql}", (since, value)
        ).fetchone()
        return int(row[0])

    def recent_logins(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT at, ip, account, ok FROM login_events ORDER BY at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------------------------- accounts

    def _account(self, name: str) -> sqlite3.Row | None:
        return self._connection.execute(
            "SELECT * FROM accounts WHERE name_key = ?", (name.casefold(),)
        ).fetchone()

    def settings(self, name: str) -> dict[str, Any]:
        row = self._account(name)
        if row is None:
            return {}
        try:
            value = json.loads(row["settings"])
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def css(self, name: str) -> str:
        row = self._account(name)
        return str(row["css"]) if row is not None else ""

    def _upsert(self, name: str, column: str, value: str) -> None:
        assert column in {"settings", "css"}
        with self._connection:
            self._connection.execute(
                f"""INSERT INTO accounts (name_key, {column}, updated) VALUES (?, ?, ?)
                    ON CONFLICT(name_key) DO UPDATE SET {column} = excluded.{column},
                    updated = excluded.updated""",
                (name.casefold(), value, time.time()),
            )

    def save_settings(self, name: str, settings: dict[str, Any]) -> None:
        self._upsert(name, "settings", json.dumps(settings, ensure_ascii=False, separators=(",", ":")))

    def save_css(self, name: str, css: str) -> None:
        self._upsert(name, "css", css)

    # ------------------------------------------------------------------- skins

    def skin_library_initialized(self, name: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM skin_library WHERE name_key = ?", (name.casefold(),)
        ).fetchone()
        return row is not None

    def mark_skin_library(self, name: str) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO skin_library VALUES (?, ?)", (name.casefold(), time.time())
            )

    def skins(self, name: str) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            f"SELECT {SKIN_FIELDS} FROM skins WHERE name_key = ? ORDER BY id", (name.casefold(),)
        ).fetchall()
        return [{**dict(row), "active": bool(row["active"])} for row in rows]

    def skin_png(self, name: str, skin_id: int) -> tuple[bytes, str] | None:
        row = self._connection.execute(
            "SELECT png, variant FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
        ).fetchone()
        return (bytes(row["png"]), str(row["variant"])) if row is not None else None

    def active_skin(self, name: str) -> tuple[int, bytes, str] | None:
        row = self._connection.execute(
            "SELECT id, png, variant FROM skins WHERE name_key = ? AND active = 1", (name.casefold(),)
        ).fetchone()
        return (int(row["id"]), bytes(row["png"]), str(row["variant"])) if row is not None else None

    def add_skin(
        self, name: str, label: str, variant: str, png: bytes, *, active: bool = False,
        texture_url: str = "",
    ) -> int:
        assert variant in VARIANTS
        with self._connection:
            if active:
                self._connection.execute(
                    "UPDATE skins SET active = 0 WHERE name_key = ?", (name.casefold(),)
                )
            cursor = self._connection.execute(
                "INSERT INTO skins (name_key, label, variant, png, sha256, created, active, texture_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name.casefold(), label, variant, png, hashlib.sha256(png).hexdigest(), time.time(),
                 1 if active else 0, texture_url),
            )
        return int(cursor.lastrowid or 0)

    def update_skin(self, name: str, skin_id: int, *, label: str | None = None,
                    variant: str | None = None) -> bool:
        changes, values = [], []
        if label is not None:
            changes.append("label = ?")
            values.append(label)
        if variant is not None:
            assert variant in VARIANTS
            # The signed in-game texture no longer matches a changed arm model.
            changes += ["variant = ?", "texture_url = ''"]
            values.append(variant)
        if not changes:
            return False
        with self._connection:
            cursor = self._connection.execute(
                f"UPDATE skins SET {', '.join(changes)} WHERE name_key = ? AND id = ?",
                (*values, name.casefold(), skin_id),
            )
        return cursor.rowcount > 0

    def delete_skin(self, name: str, skin_id: int) -> bool:
        with self._connection:
            cursor = self._connection.execute(
                "DELETE FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
            )
        return cursor.rowcount > 0

    def activate_skin(self, name: str, skin_id: int, texture_url: str = "") -> bool:
        with self._connection:
            exists = self._connection.execute(
                "SELECT 1 FROM skins WHERE name_key = ? AND id = ?", (name.casefold(), skin_id)
            ).fetchone()
            if exists is None:
                return False
            self._connection.execute("UPDATE skins SET active = 0 WHERE name_key = ?", (name.casefold(),))
            self._connection.execute(
                "UPDATE skins SET active = 1, texture_url = CASE WHEN ? = '' THEN texture_url ELSE ? END "
                "WHERE name_key = ? AND id = ?",
                (texture_url, texture_url, name.casefold(), skin_id),
            )
        return True

    # ------------------------------------------------------------ player cache

    def cache_player(self, name: str, data: dict[str, Any]) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT OR REPLACE INTO player_cache VALUES (?, ?, ?)",
                (name.casefold(), json.dumps(data, ensure_ascii=False), time.time()),
            )

    def cached_player(self, name: str) -> tuple[dict[str, Any], float] | None:
        row = self._connection.execute(
            "SELECT data, updated FROM player_cache WHERE name_key = ?", (name.casefold(),)
        ).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(row["data"])
        except ValueError:
            return None
        return (value, float(row["updated"])) if isinstance(value, dict) else None
