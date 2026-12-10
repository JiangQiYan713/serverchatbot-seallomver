"""website.db schema, roles and the Session record."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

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
"""


VARIANTS = ("classic", "slim")


SKIN_FIELDS = "id, label, variant, sha256, created, active, texture_url, texture_value, texture_signature, servers"


ROLES = ("guest", "player", "op", "owner")


def rank(role: str) -> int:
    return ROLES.index(role) if role in ROLES else 0


@dataclass(frozen=True, slots=True)
class Session:
    """``role`` is what the session may see overall: owner (an owner ID that
    entered an elevation token), op (in the op-list of at least one server),
    player or guest. ``ops`` are the servers whose op-list has the player:
    server data is only managed there."""

    token_hash: str
    name: str
    uuid: str
    role: str
    expires: float
    role_checked: float
    ops: frozenset[str] = field(default_factory=frozenset)
    elevated: bool = False

    @property
    def guest(self) -> bool:
        return self.role == "guest"

    @property
    def owner(self) -> bool:
        """An elevated owner: every server, every website-wide function."""
        return self.role == "owner"

    def server_op(self, server_id: str) -> bool:
        return self.owner or server_id in self.ops

    @classmethod
    def from_row(cls, row) -> "Session":
        keys = row.keys()
        try:
            ops = frozenset(str(s) for s in json.loads(row["ops"])) if "ops" in keys else frozenset()
        except (TypeError, ValueError):
            ops = frozenset()
        return cls(row["token_hash"], row["name"], row["uuid"], row["role"], row["expires"], row["role_checked"],
                   ops, bool(row["elevated"]) if "elevated" in keys else False)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
