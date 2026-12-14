"""social.db (in the module's data folder of the backend shell).

Names are stored case-folded (``*_key``) with the last spelling next to them.
Channels: one public channel (id 1), one per team, one per pair of friends
(private messages). Messages keep an edit / delete / hide history.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

PUBLIC_CHANNEL = 1
PRIVACY_KEYS = ("profile_view", "profile_reuse", "follow", "dm", "birthday")
PRIVACY_LEVELS = ("self", "friends", "following", "everyone")
# who can see: wider and wider (following = people I follow, friends included)
_ALL = ("self", "friends", "following", "everyone")
# 1.2: each setting offers only the levels that make sense for it
PRIVACY_CHOICES = {"profile_view": _ALL, "profile_reuse": _ALL, "birthday": _ALL,
                   # following: only people I follow may follow me (follow back); fans already follow
                   "follow": ("self", "following", "everyone"),
                   # private messages are between friends anyway; self: nobody but owners
                   "dm": ("self", "friends")}
# old values that a list no longer offers → the closest one; anything else → "self"
# (the old "everyone except my followers / people I follow" never widen to someone hidden before)
_LEGACY = {"follow": {"friends": "following", "no_fans": "everyone", "no_following": "everyone"},
           "dm": {"no_fans": "friends", "no_following": "friends", "everyone": "friends"}}
GENDERS = ("secret", "male", "female", "nonbinary")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profiles (
    name_key TEXT PRIMARY KEY, name TEXT NOT NULL, markdown TEXT NOT NULL DEFAULT '',
    gender TEXT NOT NULL DEFAULT 'secret', status TEXT NOT NULL DEFAULT '', updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS privacy (
    name_key TEXT PRIMARY KEY, profile_view TEXT NOT NULL DEFAULT 'self', profile_reuse TEXT NOT NULL DEFAULT 'self',
    follow TEXT NOT NULL DEFAULT 'self', dm TEXT NOT NULL DEFAULT 'self');
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name_key TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL,
    kind TEXT NOT NULL, original_size INTEGER NOT NULL, stored_size INTEGER NOT NULL, encoding TEXT NOT NULL,
    data BLOB NOT NULL, width INTEGER NOT NULL DEFAULT 0, height INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS attachments_owner ON attachments(name_key);
CREATE TABLE IF NOT EXISTS follows (
    follower TEXT NOT NULL, followee TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (follower, followee));
CREATE INDEX IF NOT EXISTS follows_followee ON follows(followee);
CREATE TABLE IF NOT EXISTS dm_pins (
    name_key TEXT NOT NULL, other TEXT NOT NULL, pinned REAL NOT NULL, PRIMARY KEY (name_key, other));
CREATE TABLE IF NOT EXISTS blocks (
    blocker TEXT NOT NULL, blocked TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY (blocker, blocked));
CREATE TABLE IF NOT EXISTS names (name_key TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, team_id INTEGER, a TEXT NOT NULL DEFAULT '',
    b TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS channels_dm ON channels(a, b) WHERE kind = 'dm';
CREATE TABLE IF NOT EXISTS members (
    channel_id INTEGER NOT NULL, name_key TEXT NOT NULL, joined REAL NOT NULL, left_at REAL NOT NULL DEFAULT 0,
    moderator INTEGER NOT NULL DEFAULT 0, muted_until REAL NOT NULL DEFAULT 0, banned_at REAL NOT NULL DEFAULT 0,
    last_read INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (channel_id, name_key));
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, channel_id INTEGER NOT NULL, sender TEXT NOT NULL,
    sender_name TEXT NOT NULL, kind TEXT NOT NULL, html TEXT NOT NULL, plain TEXT NOT NULL,
    server TEXT NOT NULL DEFAULT '', created REAL NOT NULL, updated REAL NOT NULL,
    edited INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0,
    extra TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS messages_channel ON messages(channel_id, id);
CREATE INDEX IF NOT EXISTS messages_updated ON messages(channel_id, updated);
CREATE TABLE IF NOT EXISTS message_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, html TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS history_message ON message_history(message_id);
CREATE TABLE IF NOT EXISTS red_packets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL DEFAULT 0, sender TEXT NOT NULL,
    total INTEGER NOT NULL, count INTEGER NOT NULL, mode TEXT NOT NULL, sigma REAL NOT NULL DEFAULT 0,
    amounts TEXT NOT NULL, claims TEXT NOT NULL DEFAULT '[]', created REAL NOT NULL,
    refunded INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bridge (
    server_id TEXT PRIMARY KEY, to_game INTEGER NOT NULL DEFAULT 1, from_game INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, level INTEGER NOT NULL DEFAULT 1,
    pool INTEGER NOT NULL DEFAULT 0, notice TEXT NOT NULL DEFAULT '', join_mode TEXT NOT NULL DEFAULT 'open',
    join_condition TEXT NOT NULL DEFAULT '', avatar BLOB, thumb BLOB, channel_id INTEGER NOT NULL,
    created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS team_members (
    team_id INTEGER NOT NULL, name_key TEXT NOT NULL PRIMARY KEY, role TEXT NOT NULL, joined REAL NOT NULL);
CREATE TABLE IF NOT EXISTS contributions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, name_key TEXT NOT NULL, paid INTEGER NOT NULL,
    received INTEGER NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS contributions_name ON contributions(name_key, at);
CREATE INDEX IF NOT EXISTS contributions_team ON contributions(team_id);
CREATE TABLE IF NOT EXISTS pool_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL,
    kind TEXT NOT NULL, amount INTEGER NOT NULL, pool INTEGER NOT NULL, other TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS pool_log_team ON pool_log(team_id, at);
CREATE TABLE IF NOT EXISTS activity (name_key TEXT PRIMARY KEY, web REAL NOT NULL DEFAULT 0, game REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS team_requests (
    team_id INTEGER NOT NULL, name_key TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY (team_id, name_key));
CREATE TABLE IF NOT EXISTS team_bans (
    team_id INTEGER NOT NULL, name_key TEXT NOT NULL, by_name TEXT NOT NULL, at REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '', PRIMARY KEY (team_id, name_key));
CREATE TABLE IF NOT EXISTS team_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL,
    kind TEXT NOT NULL, target TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS team_events_team ON team_events(team_id, at);
CREATE TABLE IF NOT EXISTS team_leaves (name_key TEXT NOT NULL, team_id INTEGER NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS team_leaves_name ON team_leaves(name_key, at);
"""


# Columns added after 1.0 (older databases get them on start): (table, column, definition)
ADDED_COLUMNS = [
    # 1.2: '' = not chosen yet (follows the birthday's own public switch)
    ("privacy", "birthday", "TEXT NOT NULL DEFAULT ''"),
    # 1.3: which of the owner's CSS slots styles the profile (0 = the viewer's own look)
    ("profiles", "css_slot", "INTEGER NOT NULL DEFAULT 0"),
    # 1.4.0-alpha.3: joining needs a leader's / vice leader's approval
    ("teams", "approval", "INTEGER NOT NULL DEFAULT 0"),
]


class SocialStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=OFF")
        self.db.executescript(SCHEMA)
        for table, column, definition in ADDED_COLUMNS:
            if column not in {row[1] for row in self.db.execute(f"PRAGMA table_info({table})").fetchall()}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        if self.db.execute("SELECT 1 FROM channels WHERE id = ?", (PUBLIC_CHANNEL,)).fetchone() is None:
            self.db.execute("INSERT INTO channels (id, kind, created) VALUES (?, 'public', ?)", (PUBLIC_CHANNEL, time.time()))
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.db.execute(sql, args).fetchall()]

    # ------------------------------------------------------------ settings, names, activity

    def setting(self, key: str, default: Any = None) -> Any:
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (key, json.dumps(value, ensure_ascii=False)))

    def remember_name(self, name: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO names VALUES (?, ?)", (name.casefold(), name))

    def name_of(self, key: str) -> str:
        row = self.db.execute("SELECT name FROM names WHERE name_key = ?", (key.casefold(),)).fetchone()
        return str(row[0]) if row else key

    def known(self, name: str) -> bool:
        return self.db.execute("SELECT 1 FROM names WHERE name_key = ?", (name.casefold(),)).fetchone() is not None

    def search_names(self, query: str, limit: int = 20) -> list[str]:
        rows = self.db.execute("SELECT name FROM names WHERE name_key LIKE ? ORDER BY name_key LIMIT ?",
                               (f"%{query.casefold()}%", limit)).fetchall()
        return [r[0] for r in rows]

    def touch(self, name: str, where: str) -> None:
        assert where in ("web", "game")
        with self.db:
            self.db.execute(f"INSERT INTO activity (name_key, {where}) VALUES (?, ?) ON CONFLICT(name_key) "
                            f"DO UPDATE SET {where} = excluded.{where}", (name.casefold(), time.time()))

    def last_active(self, name: str) -> float:
        row = self.db.execute("SELECT MAX(web, game) FROM activity WHERE name_key = ?", (name.casefold(),)).fetchone()
        return float(row[0]) if row and row[0] else 0.0

    # ------------------------------------------------------------ profiles and privacy

    def profile(self, name: str) -> dict[str, Any]:
        row = self._one("SELECT * FROM profiles WHERE name_key = ?", (name.casefold(),))
        return row or {"name_key": name.casefold(), "name": name, "markdown": "", "gender": "secret", "status": "",
                       "updated": 0, "css_slot": 0}

    def save_profile(self, name: str, markdown: str, gender: str, status: str, css_slot: int = 0) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO profiles (name_key, name, markdown, gender, status, updated, css_slot) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(name_key) DO UPDATE SET name = excluded.name, "
                "markdown = excluded.markdown, gender = excluded.gender, status = excluded.status, "
                "updated = excluded.updated, css_slot = excluded.css_slot",
                (name.casefold(), name, markdown, gender, status, time.time(), css_slot))

    def privacy(self, name: str) -> dict[str, str]:
        """Each setting (birthday may be '': not chosen yet)."""
        row = self._one("SELECT * FROM privacy WHERE name_key = ?", (name.casefold(),)) or {}
        result = {}
        for key in PRIVACY_KEYS:
            value = row.get(key, "" if key == "birthday" else "self")
            if value and value not in PRIVACY_CHOICES[key]:
                value = _LEGACY.get(key, {}).get(value, "self")
            result[key] = value
        return result

    def save_privacy(self, name: str, values: dict[str, str]) -> None:
        merged = {**self.privacy(name), **values}
        with self.db:
            self.db.execute(f"INSERT OR REPLACE INTO privacy (name_key, {', '.join(PRIVACY_KEYS)}) VALUES "
                            f"(?, {', '.join('?' for _ in PRIVACY_KEYS)})",
                            (name.casefold(), *(merged[k] for k in PRIVACY_KEYS)))

    # ------------------------------------------------------------ pinned conversations

    def dm_pins(self, name: str) -> dict[str, float]:
        return {r[0]: float(r[1]) for r in self.db.execute("SELECT other, pinned FROM dm_pins WHERE name_key = ?",
                                                             (name.casefold(),))}

    def pin_dm(self, name: str, other: str, pinned: bool) -> None:
        with self.db:
            if pinned:
                self.db.execute("INSERT OR REPLACE INTO dm_pins VALUES (?, ?, ?)",
                                (name.casefold(), other.casefold(), time.time()))
            else:
                self.db.execute("DELETE FROM dm_pins WHERE name_key = ? AND other = ?", (name.casefold(), other.casefold()))

    # ------------------------------------------------------------ attachments

    def attachments(self, name: str) -> list[dict[str, Any]]:
        return self._all("SELECT id, filename, mime, kind, original_size, stored_size, width, height, created "
                         "FROM attachments WHERE name_key = ? ORDER BY id", (name.casefold(),))

    def attachment(self, attachment_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM attachments WHERE id = ?", (attachment_id,))

    def attachment_named(self, name: str, filename: str) -> dict[str, Any] | None:
        return self._one("SELECT id, filename, mime, kind, width, height FROM attachments WHERE name_key = ? "
                         "AND filename = ? COLLATE NOCASE", (name.casefold(), filename))

    def used_bytes(self, name: str) -> int:
        row = self.db.execute("SELECT COALESCE(SUM(stored_size), 0) FROM attachments WHERE name_key = ?",
                              (name.casefold(),)).fetchone()
        return int(row[0])

    def add_attachment(self, name: str, filename: str, mime: str, kind: str, original: int, data: bytes,
                       encoding: str, width: int, height: int) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO attachments (name_key, filename, mime, kind, original_size, stored_size, encoding, data, "
                "width, height, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name.casefold(), filename, mime, kind, original, len(data), encoding, data, width, height, time.time()))
        return int(cursor.lastrowid)

    def delete_attachment(self, name: str, attachment_id: int) -> bool:
        with self.db:
            cursor = self.db.execute("DELETE FROM attachments WHERE id = ? AND name_key = ?", (attachment_id, name.casefold()))
        return cursor.rowcount > 0

    # ------------------------------------------------------------ follows and blocks

    def follow(self, follower: str, followee: str) -> bool:
        with self.db:
            cursor = self.db.execute("INSERT OR IGNORE INTO follows VALUES (?, ?, ?)",
                                     (follower.casefold(), followee.casefold(), time.time()))
        return cursor.rowcount > 0

    def unfollow(self, follower: str, followee: str) -> bool:
        with self.db:
            cursor = self.db.execute("DELETE FROM follows WHERE follower = ? AND followee = ?",
                                     (follower.casefold(), followee.casefold()))
        return cursor.rowcount > 0

    def follows(self, follower: str, followee: str) -> bool:
        return self.db.execute("SELECT 1 FROM follows WHERE follower = ? AND followee = ?",
                               (follower.casefold(), followee.casefold())).fetchone() is not None

    def friends(self, a: str, b: str) -> bool:
        return self.follows(a, b) and self.follows(b, a)

    def following(self, name: str) -> list[dict[str, Any]]:
        return self._all("SELECT f.followee AS key, f.created, COALESCE(n.name, f.followee) AS name FROM follows f "
                         "LEFT JOIN names n ON n.name_key = f.followee WHERE f.follower = ? ORDER BY f.created DESC",
                         (name.casefold(),))

    def followers(self, name: str) -> list[dict[str, Any]]:
        return self._all("SELECT f.follower AS key, f.created, COALESCE(n.name, f.follower) AS name FROM follows f "
                         "LEFT JOIN names n ON n.name_key = f.follower WHERE f.followee = ? ORDER BY f.created DESC",
                         (name.casefold(),))

    def friend_keys(self, name: str) -> list[str]:
        key = name.casefold()
        rows = self.db.execute("SELECT a.followee FROM follows a JOIN follows b ON b.follower = a.followee "
                               "AND b.followee = a.follower WHERE a.follower = ?", (key,)).fetchall()
        return [r[0] for r in rows]

    def block(self, blocker: str, blocked: str) -> bool:
        with self.db:
            cursor = self.db.execute("INSERT OR IGNORE INTO blocks VALUES (?, ?, ?)",
                                     (blocker.casefold(), blocked.casefold(), time.time()))
            # blocking also ends the follow both ways
            self.db.execute("DELETE FROM follows WHERE (follower = ? AND followee = ?) OR (follower = ? AND followee = ?)",
                            (blocker.casefold(), blocked.casefold(), blocked.casefold(), blocker.casefold()))
        return cursor.rowcount > 0

    def unblock(self, blocker: str, blocked: str) -> bool:
        with self.db:
            cursor = self.db.execute("DELETE FROM blocks WHERE blocker = ? AND blocked = ?",
                                     (blocker.casefold(), blocked.casefold()))
        return cursor.rowcount > 0

    def blocked(self, blocker: str, blocked: str) -> bool:
        return self.db.execute("SELECT 1 FROM blocks WHERE blocker = ? AND blocked = ?",
                               (blocker.casefold(), blocked.casefold())).fetchone() is not None

    def blocks(self, blocker: str) -> list[dict[str, Any]]:
        return self._all("SELECT b.blocked AS key, b.created, COALESCE(n.name, b.blocked) AS name FROM blocks b "
                         "LEFT JOIN names n ON n.name_key = b.blocked WHERE b.blocker = ? ORDER BY b.created DESC",
                         (blocker.casefold(),))

    def blocked_keys(self, blocker: str) -> set[str]:
        return {r[0] for r in self.db.execute("SELECT blocked FROM blocks WHERE blocker = ?", (blocker.casefold(),))}

    # ------------------------------------------------------------ channels and members

    def channel(self, channel_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM channels WHERE id = ?", (channel_id,))

    def dm_channel(self, a: str, b: str, create: bool = True) -> dict[str, Any] | None:
        first, second = sorted((a.casefold(), b.casefold()))
        row = self._one("SELECT * FROM channels WHERE kind = 'dm' AND a = ? AND b = ?", (first, second))
        if row is None and create:
            with self.db:
                self.db.execute("INSERT INTO channels (kind, a, b, created) VALUES ('dm', ?, ?, ?)",
                                (first, second, time.time()))
            row = self._one("SELECT * FROM channels WHERE kind = 'dm' AND a = ? AND b = ?", (first, second))
        return row

    def dm_channels(self, name: str) -> list[dict[str, Any]]:
        key = name.casefold()
        return self._all("SELECT * FROM channels WHERE kind = 'dm' AND (a = ? OR b = ?)", (key, key))

    def member(self, channel_id: int, name: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM members WHERE channel_id = ? AND name_key = ?", (channel_id, name.casefold()))

    def join(self, channel_id: int, name: str) -> None:
        now = time.time()
        with self.db:
            self.db.execute(
                "INSERT INTO members (channel_id, name_key, joined) VALUES (?, ?, ?) ON CONFLICT(channel_id, name_key) "
                "DO UPDATE SET left_at = 0, joined = CASE WHEN left_at > 0 THEN excluded.joined ELSE joined END",
                (channel_id, name.casefold(), now))

    def leave(self, channel_id: int, name: str) -> None:
        with self.db:
            self.db.execute("UPDATE members SET left_at = ? WHERE channel_id = ? AND name_key = ? AND left_at = 0",
                            (time.time(), channel_id, name.casefold()))

    def set_member(self, channel_id: int, name: str, **values: Any) -> None:
        """moderator / muted_until / banned_at / last_read (a member row is created if needed)."""
        assert set(values) <= {"moderator", "muted_until", "banned_at", "last_read"}
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO members (channel_id, name_key, joined, left_at) VALUES (?, ?, ?, ?)",
                            (channel_id, name.casefold(), time.time(), time.time()))
            for key, value in values.items():
                self.db.execute(f"UPDATE members SET {key} = ? WHERE channel_id = ? AND name_key = ?",
                                (value, channel_id, name.casefold()))

    def members(self, channel_id: int) -> list[dict[str, Any]]:
        return self._all("SELECT m.*, COALESCE(n.name, m.name_key) AS name FROM members m LEFT JOIN names n "
                         "ON n.name_key = m.name_key WHERE m.channel_id = ? ORDER BY m.name_key", (channel_id,))

    def member_channels(self, name: str) -> list[dict[str, Any]]:
        """Channels this player ever joined (public / team), for exports."""
        return self._all("SELECT c.*, m.joined, m.left_at, m.banned_at FROM members m JOIN channels c ON c.id = m.channel_id "
                         "WHERE m.name_key = ? AND c.kind != 'dm'", (name.casefold(),))

    # ------------------------------------------------------------ messages

    def add_message(self, channel_id: int, sender: str, kind: str, html: str, plain: str, *, server: str = "",
                    extra: dict[str, Any] | None = None) -> int:
        now = time.time()
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO messages (channel_id, sender, sender_name, kind, html, plain, server, created, updated, extra) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (channel_id, sender.casefold(), sender, kind, html, plain, server, now, now,
                 json.dumps(extra or {}, ensure_ascii=False)))
        return int(cursor.lastrowid)

    def message(self, message_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM messages WHERE id = ?", (message_id,))

    def messages(self, channel_id: int, *, after: int = 0, before: int = 0, since: float = 0.0, limit: int = 50,
                 until: float = 0.0, from_time: float = 0.0) -> list[dict[str, Any]]:
        """Newest ``limit`` (before an id), or newer than ``after``, or changed since ``since``;
        ``until`` / ``from_time`` cut by creation time (bans, team membership)."""
        where, args = ["channel_id = ?"], [channel_id]
        if after:
            where.append("id > ?")
            args.append(after)
        if before:
            where.append("id < ?")
            args.append(before)
        if since:
            where.append("updated > ?")
            args.append(since)
        if until:
            where.append("created <= ?")
            args.append(until)
        if from_time:
            where.append("created >= ?")
            args.append(from_time)
        order = "ASC" if after or since else "DESC"
        rows = self._all(f"SELECT * FROM messages WHERE {' AND '.join(where)} ORDER BY id {order} LIMIT ?",
                         (*args, limit))
        return rows if order == "ASC" else list(reversed(rows))

    def search_messages(self, channel_id: int, *, sender: str = "", text: str = "", kind: str = "",
                        start: float = 0.0, end: float = 0.0, until: float = 0.0, limit: int = 200) -> list[dict[str, Any]]:
        """Newest first. ``text`` only matches messages that were not deleted."""
        where, args = ["channel_id = ?"], [channel_id]
        if sender:
            where.append("sender = ?")
            args.append(sender.casefold())
        if text:
            where.append("deleted = 0 AND instr(lower(plain), lower(?)) > 0")
            args.append(text)
        if kind:
            where.append("kind = ?")
            args.append(kind)
        if start:
            where.append("created >= ?")
            args.append(start)
        if end:
            where.append("created <= ?")
            args.append(end)
        if until:
            where.append("created <= ?")
            args.append(until)
        return self._all(f"SELECT * FROM messages WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", (*args, limit))

    def has_messages(self, channel_id: int, *, below: int = 0, above: int = 0, until: float = 0.0) -> bool:
        if below:
            row = self.db.execute("SELECT 1 FROM messages WHERE channel_id = ? AND id < ? LIMIT 1", (channel_id, below))
        else:
            row = self.db.execute("SELECT 1 FROM messages WHERE channel_id = ? AND id > ? AND (? = 0 OR created <= ?) LIMIT 1",
                                  (channel_id, above, until, until))
        return row.fetchone() is not None

    def all_messages(self, channel_id: int, *, from_time: float = 0.0, until: float = 0.0) -> list[dict[str, Any]]:
        where, args = ["channel_id = ?"], [channel_id]
        if from_time:
            where.append("created >= ?")
            args.append(from_time)
        if until:
            where.append("created <= ?")
            args.append(until)
        return self._all(f"SELECT * FROM messages WHERE {' AND '.join(where)} ORDER BY id", tuple(args))

    def update_message(self, message_id: int, actor: str, action: str, **values: Any) -> None:
        """Changes a message and writes the history line (the old text for edits / deletes)."""
        assert set(values) <= {"html", "plain", "edited", "deleted", "hidden", "extra"}
        old = self.message(message_id)
        if old is None:
            return
        with self.db:
            self.db.execute("INSERT INTO message_history (message_id, at, actor, action, html) VALUES (?, ?, ?, ?, ?)",
                            (message_id, time.time(), actor, action, old["html"] if action in ("edit", "delete") else ""))
            sets = "".join(f"{k} = ?, " for k in values)
            self.db.execute(f"UPDATE messages SET {sets}updated = ? WHERE id = ?",
                            (*values.values(), time.time(), message_id))

    def history(self, message_id: int) -> list[dict[str, Any]]:
        return self._all("SELECT at, actor, action, html FROM message_history WHERE message_id = ? ORDER BY id", (message_id,))

    def unread(self, channel_id: int, name: str, last_read: int) -> int:
        row = self.db.execute("SELECT COUNT(*) FROM messages WHERE channel_id = ? AND id > ? AND sender != ? "
                              "AND deleted = 0", (channel_id, last_read, name.casefold())).fetchone()
        return int(row[0])

    def last_message(self, channel_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM messages WHERE channel_id = ? ORDER BY id DESC LIMIT 1", (channel_id,))

    def purge_messages(self, before: float) -> int:
        with self.db:
            ids = [r[0] for r in self.db.execute("SELECT id FROM messages WHERE created < ?", (before,))]
            self.db.executemany("DELETE FROM message_history WHERE message_id = ?", [(i,) for i in ids])
            cursor = self.db.execute("DELETE FROM messages WHERE created < ?", (before,))
            self.db.execute("DELETE FROM red_packets WHERE created < ? AND refunded = 1", (before,))
        return cursor.rowcount

    # ------------------------------------------------------------ red packets

    def add_red_packet(self, sender: str, total: int, amounts: list[int], mode: str, sigma: float) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO red_packets (sender, total, count, mode, sigma, amounts, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (sender, total, len(amounts), mode, sigma, json.dumps(amounts), time.time()))
        return int(cursor.lastrowid)

    def set_packet_message(self, packet_id: int, message_id: int) -> None:
        with self.db:
            self.db.execute("UPDATE red_packets SET message_id = ? WHERE id = ?", (message_id, packet_id))

    def red_packet(self, packet_id: int) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM red_packets WHERE id = ?", (packet_id,))
        if row is not None:
            row["amounts"] = json.loads(row["amounts"])
            row["claims"] = json.loads(row["claims"])
        return row

    def claim_packet(self, packet_id: int, name: str) -> int | None:
        """The next amount for ``name`` (None: nothing left, already claimed or refunded)."""
        with self.db:
            row = self.red_packet(packet_id)
            if row is None or row["refunded"] or any(c["key"] == name.casefold() for c in row["claims"]):
                return None
            if len(row["claims"]) >= len(row["amounts"]):
                return None
            amount = int(row["amounts"][len(row["claims"])])
            claims = [*row["claims"], {"key": name.casefold(), "name": name, "amount": amount, "at": time.time()}]
            self.db.execute("UPDATE red_packets SET claims = ? WHERE id = ?", (json.dumps(claims, ensure_ascii=False), packet_id))
        return amount

    def unclaim_packet(self, packet_id: int, name: str) -> None:
        """The coins could not be paid out: the share goes back to the packet."""
        with self.db:
            row = self.red_packet(packet_id)
            if row is None:
                return
            claims = [c for c in row["claims"] if c["key"] != name.casefold()]
            self.db.execute("UPDATE red_packets SET claims = ? WHERE id = ?", (json.dumps(claims, ensure_ascii=False), packet_id))

    def expired_packets(self, before: float) -> list[dict[str, Any]]:
        ids = [r[0] for r in self.db.execute("SELECT id FROM red_packets WHERE refunded = 0 AND created < ?", (before,))]
        return [p for p in (self.red_packet(i) for i in ids) if p is not None]

    def mark_refunded(self, packet_id: int) -> bool:
        with self.db:
            cursor = self.db.execute("UPDATE red_packets SET refunded = 1 WHERE id = ? AND refunded = 0", (packet_id,))
        return cursor.rowcount > 0

    # ------------------------------------------------------------ bridge

    def bridge(self) -> dict[str, dict[str, bool]]:
        return {r["server_id"]: {"toGame": bool(r["to_game"]), "fromGame": bool(r["from_game"])}
                for r in self._all("SELECT * FROM bridge")}

    def set_bridge(self, server_id: str, to_game: bool, from_game: bool) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO bridge VALUES (?, ?, ?)", (server_id, int(to_game), int(from_game)))

    # ------------------------------------------------------------ teams

    def teams(self) -> list[dict[str, Any]]:
        return self._all("SELECT t.id, t.name, t.level, t.pool, t.join_mode, t.join_condition, t.approval, t.created, "
                         "t.thumb IS NOT NULL AS has_avatar, (SELECT COUNT(*) FROM team_members m WHERE m.team_id = t.id) "
                         "AS members FROM teams t ORDER BY t.level DESC, members DESC, t.name_key")

    def team(self, team_id: int) -> dict[str, Any] | None:
        return self._one("SELECT id, name, name_key, level, pool, notice, join_mode, join_condition, approval, channel_id, created, "
                         "thumb IS NOT NULL AS has_avatar FROM teams WHERE id = ?", (team_id,))

    def team_by_channel(self, channel_id: int) -> dict[str, Any] | None:
        row = self.db.execute("SELECT id FROM teams WHERE channel_id = ?", (channel_id,)).fetchone()
        return self.team(int(row[0])) if row else None

    def team_name_taken(self, name: str, skip: int = 0) -> bool:
        return self.db.execute("SELECT 1 FROM teams WHERE name_key = ? AND id != ?", (name.casefold(), skip)).fetchone() is not None

    def create_team(self, name: str, leader: str) -> int:
        now = time.time()
        with self.db:
            channel = self.db.execute("INSERT INTO channels (kind, created) VALUES ('team', ?)", (now,)).lastrowid
            team_id = self.db.execute("INSERT INTO teams (name, name_key, channel_id, created) VALUES (?, ?, ?, ?)",
                                      (name, name.casefold(), channel, now)).lastrowid
            self.db.execute("UPDATE channels SET team_id = ? WHERE id = ?", (team_id, channel))
            self.db.execute("INSERT INTO team_members VALUES (?, ?, 'leader', ?)", (team_id, leader.casefold(), now))
            self.db.execute("INSERT OR REPLACE INTO members (channel_id, name_key, joined) VALUES (?, ?, ?)",
                            (channel, leader.casefold(), now))
        return int(team_id)

    def delete_team(self, team_id: int) -> None:
        team = self.team(team_id)
        if team is None:
            return
        with self.db:
            self.db.execute("DELETE FROM team_members WHERE team_id = ?", (team_id,))
            self.db.execute("DELETE FROM team_requests WHERE team_id = ?", (team_id,))
            self.db.execute("DELETE FROM team_bans WHERE team_id = ?", (team_id,))
            self.db.execute("DELETE FROM teams WHERE id = ?", (team_id,))
            self.db.execute("UPDATE members SET left_at = ? WHERE channel_id = ? AND left_at = 0",
                            (time.time(), team["channel_id"]))

    def update_team(self, team_id: int, **values: Any) -> None:
        assert set(values) <= {"name", "name_key", "notice", "join_mode", "join_condition", "approval", "level", "avatar",
                               "thumb"}
        with self.db:
            sets = ", ".join(f"{k} = ?" for k in values)
            self.db.execute(f"UPDATE teams SET {sets} WHERE id = ?", (*values.values(), team_id))

    def team_avatar(self, team_id: int, thumb: bool) -> bytes | None:
        row = self.db.execute(f"SELECT {'thumb' if thumb else 'avatar'} FROM teams WHERE id = ?", (team_id,)).fetchone()
        return bytes(row[0]) if row and row[0] is not None else None

    def team_of(self, name: str) -> dict[str, Any] | None:
        """{team_id, role, joined} of the player's team, or None."""
        return self._one("SELECT * FROM team_members WHERE name_key = ?", (name.casefold(),))

    def team_members(self, team_id: int) -> list[dict[str, Any]]:
        return self._all(
            "SELECT m.name_key, m.role, m.joined, COALESCE(n.name, m.name_key) AS name, "
            "COALESCE((SELECT SUM(received) FROM contributions c WHERE c.team_id = m.team_id AND c.name_key = m.name_key), 0) "
            "AS contributed FROM team_members m LEFT JOIN names n ON n.name_key = m.name_key WHERE m.team_id = ? "
            "ORDER BY CASE m.role WHEN 'leader' THEN 0 WHEN 'vice' THEN 1 ELSE 2 END, contributed DESC, m.name_key",
            (team_id,))

    def add_team_member(self, team_id: int, name: str, channel_id: int) -> None:
        with self.db:
            self.db.execute("INSERT INTO team_members VALUES (?, ?, 'member', ?)", (team_id, name.casefold(), time.time()))
            self.db.execute("DELETE FROM team_requests WHERE name_key = ?", (name.casefold(),))
            self.db.execute("INSERT INTO members (channel_id, name_key, joined) VALUES (?, ?, ?) ON CONFLICT(channel_id, "
                            "name_key) DO UPDATE SET left_at = 0, joined = excluded.joined",
                            (channel_id, name.casefold(), time.time()))

    def remove_team_member(self, team_id: int, name: str, channel_id: int) -> None:
        """Contributions are kept (they stay on the board under the team)."""
        with self.db:
            self.db.execute("DELETE FROM team_members WHERE team_id = ? AND name_key = ?", (team_id, name.casefold()))
            self.db.execute("UPDATE members SET left_at = ? WHERE channel_id = ? AND name_key = ? AND left_at = 0",
                            (time.time(), channel_id, name.casefold()))

    def set_team_role(self, team_id: int, name: str, role: str) -> None:
        assert role in ("leader", "vice", "member")
        with self.db:
            self.db.execute("UPDATE team_members SET role = ? WHERE team_id = ? AND name_key = ?",
                            (role, team_id, name.casefold()))

    # ------------------------------------------------------------ join requests, blacklist, member history

    def request_join(self, team_id: int, name: str) -> None:
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO team_requests VALUES (?, ?, ?)", (team_id, name.casefold(), time.time()))

    def drop_requests(self, name: str, team_id: int | None = None) -> int:
        with self.db:
            if team_id is None:
                return self.db.execute("DELETE FROM team_requests WHERE name_key = ?", (name.casefold(),)).rowcount
            return self.db.execute("DELETE FROM team_requests WHERE team_id = ? AND name_key = ?",
                                   (team_id, name.casefold())).rowcount

    def team_requests(self, team_id: int) -> list[dict[str, Any]]:
        return self._all("SELECT r.name_key, COALESCE(n.name, r.name_key) AS name, r.at FROM team_requests r "
                         "LEFT JOIN names n ON n.name_key = r.name_key WHERE r.team_id = ? ORDER BY r.at", (team_id,))

    def requested_teams(self, name: str) -> set[int]:
        return {int(r[0]) for r in self.db.execute("SELECT team_id FROM team_requests WHERE name_key = ?", (name.casefold(),))}

    def ban_from_team(self, team_id: int, name: str, by: str, note: str = "") -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO team_bans VALUES (?, ?, ?, ?, ?)",
                            (team_id, name.casefold(), by, time.time(), note))
            self.db.execute("DELETE FROM team_requests WHERE team_id = ? AND name_key = ?", (team_id, name.casefold()))

    def unban_from_team(self, team_id: int, name: str) -> int:
        with self.db:
            return self.db.execute("DELETE FROM team_bans WHERE team_id = ? AND name_key = ?",
                                   (team_id, name.casefold())).rowcount

    def team_bans(self, team_id: int) -> list[dict[str, Any]]:
        return self._all("SELECT b.name_key, COALESCE(n.name, b.name_key) AS name, b.by_name, b.at, b.note FROM team_bans b "
                         "LEFT JOIN names n ON n.name_key = b.name_key WHERE b.team_id = ? ORDER BY b.at DESC", (team_id,))

    def banned_teams(self, name: str) -> set[int]:
        return {int(r[0]) for r in self.db.execute("SELECT team_id FROM team_bans WHERE name_key = ?", (name.casefold(),))}

    def team_event(self, team_id: int, actor: str, kind: str, target: str = "", note: str = "") -> None:
        with self.db:
            self.db.execute("INSERT INTO team_events (team_id, at, actor, kind, target, note) VALUES (?, ?, ?, ?, ?, ?)",
                            (team_id, time.time(), actor, kind, target, note))

    def team_events(self, team_id: int, limit: int = 500) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM team_events WHERE team_id = ? ORDER BY id DESC LIMIT ?", (team_id, limit))

    def purge_team_events(self, before: float) -> None:
        with self.db:
            self.db.execute("DELETE FROM team_events WHERE at < ?", (before,))
            self.db.execute("DELETE FROM team_leaves WHERE at < ?", (before,))

    def record_leave(self, name: str, team_id: int) -> None:
        with self.db:
            self.db.execute("INSERT INTO team_leaves VALUES (?, ?, ?)", (name.casefold(), team_id, time.time()))

    def last_leave(self, name: str, team_id: int | None = None) -> float:
        """When the player last left a team of their own accord (that team, or any)."""
        if team_id is None:
            row = self.db.execute("SELECT MAX(at) FROM team_leaves WHERE name_key = ?", (name.casefold(),)).fetchone()
        else:
            row = self.db.execute("SELECT MAX(at) FROM team_leaves WHERE name_key = ? AND team_id = ?",
                                  (name.casefold(), team_id)).fetchone()
        return float(row[0] or 0)

    # ------------------------------------------------------------ team coins

    def contribute(self, team_id: int, name: str, paid: int, received: int, pool_cap: int) -> int:
        """Adds to the pool; returns the new pool."""
        with self.db:
            pool = int(self.db.execute("SELECT pool FROM teams WHERE id = ?", (team_id,)).fetchone()[0]) + received
            if pool > pool_cap:
                raise ValueError("贡献库会超过上限")
            self.db.execute("UPDATE teams SET pool = ? WHERE id = ?", (pool, team_id))
            self.db.execute("INSERT INTO contributions (team_id, name_key, paid, received, at) VALUES (?, ?, ?, ?, ?)",
                            (team_id, name.casefold(), paid, received, time.time()))
            self._log(team_id, name, "contribute", received, pool, note=f"支付 {paid}" if paid != received else "")
        return pool

    def take_from_pool(self, team_id: int, amount: int, actor: str, kind: str, other: str = "", note: str = "") -> int:
        with self.db:
            pool = int(self.db.execute("SELECT pool FROM teams WHERE id = ?", (team_id,)).fetchone()[0])
            if amount > pool:
                raise ValueError("贡献库余额不足")
            self.db.execute("UPDATE teams SET pool = ? WHERE id = ?", (pool - amount, team_id))
            self._log(team_id, actor, kind, -amount, pool - amount, other=other, note=note)
        return pool - amount

    def put_back(self, team_id: int, amount: int, actor: str, note: str) -> None:
        with self.db:
            pool = int(self.db.execute("SELECT pool FROM teams WHERE id = ?", (team_id,)).fetchone()[0]) + amount
            self.db.execute("UPDATE teams SET pool = ? WHERE id = ?", (pool, team_id))
            self._log(team_id, actor, "refund", amount, pool, note=note)

    def log(self, team_id: int, actor: str, kind: str, amount: int, other: str = "", note: str = "") -> None:
        with self.db:
            pool = int(self.db.execute("SELECT pool FROM teams WHERE id = ?", (team_id,)).fetchone()[0])
            self._log(team_id, actor, kind, amount, pool, other=other, note=note)

    def _log(self, team_id: int, actor: str, kind: str, amount: int, pool: int, other: str = "", note: str = "") -> None:
        self.db.execute("INSERT INTO pool_log (team_id, at, actor, kind, amount, pool, other, note) VALUES "
                        "(?, ?, ?, ?, ?, ?, ?, ?)", (team_id, time.time(), actor, kind, amount, pool, other, note))

    def pool_log(self, team_id: int, limit: int = 200) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM pool_log WHERE team_id = ? ORDER BY id DESC LIMIT ?", (team_id, limit))

    def delete_pool_log(self, team_id: int, ids: list[int] | None) -> int:
        with self.db:
            if ids is None:
                cursor = self.db.execute("DELETE FROM pool_log WHERE team_id = ?", (team_id,))
            else:
                cursor = self.db.executemany("DELETE FROM pool_log WHERE team_id = ? AND id = ?",
                                             [(team_id, i) for i in ids])
        return cursor.rowcount

    def purge_pool_log(self, before: float) -> None:
        with self.db:
            self.db.execute("DELETE FROM pool_log WHERE at < ?", (before,))

    def board(self, team_id: int, since: float = 0.0) -> list[dict[str, Any]]:
        return self._all(
            "SELECT c.name_key, COALESCE(n.name, c.name_key) AS name, SUM(c.received) AS received, SUM(c.paid) AS paid, "
            "EXISTS(SELECT 1 FROM team_members m WHERE m.team_id = c.team_id AND m.name_key = c.name_key) AS member "
            "FROM contributions c LEFT JOIN names n ON n.name_key = c.name_key WHERE c.team_id = ? AND c.at >= ? "
            "GROUP BY c.name_key ORDER BY received DESC, c.name_key", (team_id, since))

    def contributed(self, name: str, since: float, team_id: int | None = None) -> int:
        """Coins the player paid into a team since ``since`` (their current team by default)."""
        if team_id is None:
            membership = self.team_of(name)
            if membership is None:
                return 0
            team_id = membership["team_id"]
        row = self.db.execute("SELECT COALESCE(SUM(paid), 0) FROM contributions WHERE team_id = ? AND name_key = ? "
                              "AND at >= ?", (team_id, name.casefold(), since)).fetchone()
        return int(row[0])
