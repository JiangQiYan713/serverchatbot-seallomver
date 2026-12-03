"""website.db schema, roles and the Session record."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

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
