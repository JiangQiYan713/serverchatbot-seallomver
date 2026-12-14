"""The team tables of social.db: teams and members, join requests, the blacklist,
the member history, leaves (for the waiting times) and the contribution pool.

A mixin of ``SocialStore`` (store.py), which owns the connection, the schema and
the ``_one`` / ``_all`` helpers used here.
"""
from __future__ import annotations

import sqlite3
import time
from typing import Any


class TeamStore:
    db: sqlite3.Connection

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None: ...   # in SocialStore
    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]: ...    # in SocialStore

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
