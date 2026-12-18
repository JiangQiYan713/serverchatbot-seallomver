"""jcoin.db (in the module's data folder of the backend shell): balances, the
ledger of every change, settings, task tags and tasks, completions, progress."""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

MIN_BALANCE = -2147483646
MAX_BALANCE = 2147483647
PERIODS = ("once", "daily", "weekly", "monthly")

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS balances (
    name_key TEXT PRIMARY KEY, name TEXT NOT NULL, balance INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, name_key TEXT NOT NULL, delta INTEGER NOT NULL,
    balance INTEGER NOT NULL, kind TEXT NOT NULL, other TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ledger_name ON ledger(name_key, at);
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, parent_id INTEGER, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tag_id INTEGER, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    period TEXT NOT NULL, reward INTEGER NOT NULL, reward_hidden INTEGER NOT NULL DEFAULT 0,
    conditions TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL, updated REAL NOT NULL, updated_by TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS completions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, name_key TEXT NOT NULL, name TEXT NOT NULL,
    period_key TEXT NOT NULL, at REAL NOT NULL, reward INTEGER NOT NULL, task_name TEXT NOT NULL,
    tag_id INTEGER, server TEXT NOT NULL DEFAULT '', UNIQUE (task_id, name_key, period_key));
CREATE INDEX IF NOT EXISTS completions_name ON completions(name_key, at);
CREATE TABLE IF NOT EXISTS progress (
    task_id INTEGER NOT NULL, name_key TEXT NOT NULL, period_key TEXT NOT NULL, data TEXT NOT NULL,
    updated REAL NOT NULL, PRIMARY KEY (task_id, name_key));
CREATE TABLE IF NOT EXISTS baselines (
    task_id INTEGER NOT NULL, name_key TEXT NOT NULL, period_key TEXT NOT NULL, idx INTEGER NOT NULL,
    value REAL NOT NULL, PRIMARY KEY (task_id, name_key, period_key, idx));
CREATE TABLE IF NOT EXISTS parkour_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, name_key TEXT NOT NULL, server TEXT NOT NULL,
    course TEXT NOT NULL, time_ms INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS parkour_name ON parkour_events(name_key, at);
CREATE TABLE IF NOT EXISTS pending_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id INTEGER NOT NULL, task_name TEXT NOT NULL, name_key TEXT NOT NULL,
    name TEXT NOT NULL, server TEXT NOT NULL, commands TEXT NOT NULL, online INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS pending_server ON pending_commands(server, name_key);
"""
# jcoin 1.3: per-task servers, reward commands, limited-time dates
TASK_COLUMNS = (("servers", "TEXT NOT NULL DEFAULT '[]'"), ("commands", "TEXT NOT NULL DEFAULT ''"),
                ("command_server", "TEXT NOT NULL DEFAULT ''"), ("command_online", "INTEGER NOT NULL DEFAULT 1"),
                ("dates", "TEXT NOT NULL DEFAULT ''"))
PENDING_DAYS = 30


class BalanceError(ValueError):
    pass


def clamp(value: int) -> int:
    return max(MIN_BALANCE, min(MAX_BALANCE, value))


class JcoinStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)
        have = {row[1] for row in self._db.execute("PRAGMA table_info(tasks)").fetchall()}
        for column, kind in TASK_COLUMNS:
            if column not in have:
                self._db.execute(f"ALTER TABLE tasks ADD COLUMN {column} {kind}")
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # ------------------------------------------------------------ settings

    def setting(self, key: str, default: Any = None) -> Any:
        row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        with self._db:
            self._db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = "
                             "excluded.value", (key, json.dumps(value, ensure_ascii=False)))

    # ------------------------------------------------------------ balances

    def balance(self, name: str) -> int:
        row = self._db.execute("SELECT balance FROM balances WHERE name_key = ?", (name.casefold(),)).fetchone()
        return int(row[0]) if row else 0

    def known(self, name: str) -> str | None:
        row = self._db.execute("SELECT name FROM balances WHERE name_key = ?", (name.casefold(),)).fetchone()
        return str(row[0]) if row else None

    def balances(self, query: str = "", limit: int = 200) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT name, balance, updated FROM balances WHERE name_key LIKE ? ORDER BY balance DESC, name_key LIMIT ?",
            (f"%{query.casefold()}%", limit)).fetchall()
        return [dict(r) for r in rows]

    def all_balances(self) -> list[tuple[str, int]]:
        return [(r[0], int(r[1])) for r in self._db.execute(
            "SELECT name, balance FROM balances ORDER BY balance DESC, name_key").fetchall()]

    def _apply(self, name: str, delta: int | None, kind: str, *, value: int | None = None, other: str = "",
               note: str = "", actor: str = "", clamp_to_range: bool = False) -> int:
        """Inside a transaction: changes one balance and writes the ledger line; returns the new balance."""
        key = name.casefold()
        row = self._db.execute("SELECT balance FROM balances WHERE name_key = ?", (key,)).fetchone()
        old = int(row[0]) if row else 0
        new = value if value is not None else old + (delta or 0)
        if clamp_to_range:
            new = clamp(new)
        elif not MIN_BALANCE <= new <= MAX_BALANCE:
            raise BalanceError(f"余额必须在 {MIN_BALANCE} 到 {MAX_BALANCE} 之间")
        now = time.time()
        self._db.execute(
            "INSERT INTO balances (name_key, name, balance, updated) VALUES (?, ?, ?, ?) ON CONFLICT(name_key) "
            "DO UPDATE SET balance = excluded.balance, name = excluded.name, updated = excluded.updated",
            (key, name, new, now))
        self._db.execute("INSERT INTO ledger (at, name_key, delta, balance, kind, other, note, actor) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (now, key, new - old, new, kind, other, note, actor))
        return new

    def admin_change(self, name: str, actor: str, *, value: int | None = None, delta: int | None = None,
                     note: str = "") -> int:
        with self._db:
            return self._apply(name, delta, "admin", value=value, note=note, actor=actor)

    def transfer(self, sender: str, recipient: str, amount: int, tax: int) -> tuple[int, int]:
        """The sender pays ``amount``; the recipient gets ``amount - tax``."""
        with self._db:
            if self.balance(sender) < amount:
                raise BalanceError("余额不足")
            if self.balance(recipient) + amount - tax > MAX_BALANCE:
                raise BalanceError("对方的余额会超过上限")
            mine = self._apply(sender, -amount, "transfer_out", other=recipient,
                               note=f"税 {tax}" if tax else "", actor=sender)
            theirs = self._apply(recipient, amount - tax, "transfer_in", other=sender, actor=sender)
        return mine, theirs

    def spend(self, name: str, amount: int, kind: str, *, other: str = "", note: str = "") -> int:
        """Takes ``amount`` (> 0) from a balance that has it (module_social: red
        packets, teams); returns the new balance."""
        if amount <= 0:
            raise BalanceError("金额必须是正整数")
        with self._db:
            if self.balance(name) < amount:
                raise BalanceError("余额不足")
            return self._apply(name, -amount, kind, other=other, note=note, actor=name)

    def grant(self, name: str, amount: int, kind: str, *, other: str = "", note: str = "") -> int:
        """Adds ``amount`` (>= 0) to a balance (claims, refunds, subsidies)."""
        if amount < 0:
            raise BalanceError("金额不能是负数")
        with self._db:
            if self.balance(name) + amount > MAX_BALANCE:
                raise BalanceError("余额会超过上限")
            return self._apply(name, amount, kind, other=other, note=note)

    def ledger(self, name: str | None = None, limit: int = 30, offset: int = 0) -> list[dict[str, Any]]:
        if name is None:
            rows = self._db.execute("SELECT l.*, b.name AS name FROM ledger l LEFT JOIN balances b USING (name_key) "
                                    "ORDER BY l.id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        else:
            rows = self._db.execute("SELECT l.*, b.name AS name FROM ledger l LEFT JOIN balances b USING (name_key) "
                                    "WHERE l.name_key = ? ORDER BY l.id DESC LIMIT ? OFFSET ?",
                                    (name.casefold(), limit, offset)).fetchall()
        return [dict(r) for r in rows]

    def ledger_count(self, name: str | None = None) -> int:
        if name is None:
            return int(self._db.execute("SELECT COUNT(*) FROM ledger").fetchone()[0])
        return int(self._db.execute("SELECT COUNT(*) FROM ledger WHERE name_key = ?", (name.casefold(),)).fetchone()[0])

    # ------------------------------------------------------------ tags

    def tags(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._db.execute("SELECT id, name, parent_id FROM tags ORDER BY name").fetchall()]

    def tag(self, tag_id: int) -> dict[str, Any] | None:
        row = self._db.execute("SELECT id, name, parent_id FROM tags WHERE id = ?", (tag_id,)).fetchone()
        return dict(row) if row else None

    def _sibling_named(self, name: str, parent: int | None, skip: int | None = None) -> bool:
        rows = self._db.execute("SELECT id, name FROM tags WHERE parent_id IS ?", (parent,)).fetchall()
        return any(r["name"].casefold() == name.casefold() and r["id"] != skip for r in rows)

    def add_tag(self, name: str, parent: int | None) -> int:
        if parent is not None and self.tag(parent) is None:
            raise BalanceError("上级标签不存在")
        if self._sibling_named(name, parent):
            raise BalanceError(f"同一级已经有标签“{name}”")
        with self._db:
            cursor = self._db.execute("INSERT INTO tags (name, parent_id, created) VALUES (?, ?, ?)",
                                      (name, parent, time.time()))
        return int(cursor.lastrowid or 0)

    def rename_tag(self, tag_id: int, name: str) -> None:
        tag = self.tag(tag_id)
        if tag is None:
            raise BalanceError("标签不存在")
        if self._sibling_named(name, tag["parent_id"], skip=tag_id):
            raise BalanceError(f"同一级已经有标签“{name}”")
        with self._db:
            self._db.execute("UPDATE tags SET name = ? WHERE id = ?", (name, tag_id))

    def delete_tag(self, tag_id: int) -> None:
        if self._db.execute("SELECT 1 FROM tags WHERE parent_id = ?", (tag_id,)).fetchone() or \
                self._db.execute("SELECT 1 FROM tasks WHERE tag_id = ?", (tag_id,)).fetchone():
            raise BalanceError("标签下还有任务或下级标签，不能删除（可以重命名）")
        with self._db:
            self._db.execute("DELETE FROM tags WHERE id = ?", (tag_id,))

    def tag_subtree(self, tag_id: int) -> set[int]:
        tags = self.tags()
        result, frontier = {tag_id}, [tag_id]
        while frontier:
            current = frontier.pop()
            for tag in tags:
                if tag["parent_id"] == current and tag["id"] not in result:
                    result.add(tag["id"])
                    frontier.append(tag["id"])
        return result

    # ------------------------------------------------------------ tasks

    def tasks(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM tasks" + (" WHERE enabled = 1" if enabled_only else "") + " ORDER BY sort, id"
        return [dict(r) for r in self._db.execute(sql).fetchall()]

    def task(self, task_id: int) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row) if row else None

    def save_task(self, task_id: int | None, fields: dict[str, Any], actor: str) -> int:
        now = time.time()
        columns = ("tag_id", "name", "description", "period", "reward", "reward_hidden", "conditions", "enabled", "sort",
                   "servers", "commands", "command_server", "command_online", "dates")
        defaults = {"servers": "[]", "commands": "", "command_server": "", "command_online": 1, "dates": ""}
        values = [fields.get(c, defaults.get(c)) for c in columns]
        with self._db:
            if task_id is None:
                cursor = self._db.execute(
                    f"INSERT INTO tasks ({', '.join(columns)}, created, updated, updated_by) VALUES "
                    f"({', '.join('?' for _ in columns)}, ?, ?, ?)", (*values, now, now, actor))
                return int(cursor.lastrowid or 0)
            self._db.execute(f"UPDATE tasks SET {', '.join(c + ' = ?' for c in columns)}, updated = ?, updated_by = ? "
                             "WHERE id = ?", (*values, now, actor, task_id))
            # new conditions: progress and baselines start again
            self._db.execute("DELETE FROM progress WHERE task_id = ?", (task_id,))
            self._db.execute("DELETE FROM baselines WHERE task_id = ?", (task_id,))
        return task_id

    def set_task_servers(self, task_id: int, servers: str) -> None:
        """Only the ticked servers (1.5.0 migration): progress is kept."""
        with self._db:
            self._db.execute("UPDATE tasks SET servers = ? WHERE id = ?", (servers, task_id))

    def delete_task(self, task_id: int) -> None:
        with self._db:
            for table in ("tasks", "progress", "baselines"):
                self._db.execute(f"DELETE FROM {table} WHERE {'id' if table == 'tasks' else 'task_id'} = ?", (task_id,))

    # ------------------------------------------------------------ completions & progress

    def completed(self, task_id: int, name: str, period_key: str) -> bool:
        return self._db.execute("SELECT 1 FROM completions WHERE task_id = ? AND name_key = ? AND period_key = ?",
                                (task_id, name.casefold(), period_key)).fetchone() is not None

    def complete(self, task: dict[str, Any], name: str, period_key: str, server: str) -> int | None:
        """Records the completion and pays the reward (kept inside the balance range);
        None when it was already completed in this period."""
        with self._db:
            try:
                self._db.execute(
                    "INSERT INTO completions (task_id, name_key, name, period_key, at, reward, task_name, tag_id, server) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (task["id"], name.casefold(), name, period_key, time.time(), task["reward"], task["name"],
                     task["tag_id"], server))
            except sqlite3.IntegrityError:
                return None
            if task["reward"]:
                return self._apply(name, task["reward"], "task", note=task["name"], other=server,
                                   clamp_to_range=True)
            return self.balance(name)

    def _completion_filter(self, name: str, tag_ids: Iterable[int] | None) -> tuple[str, list[Any]]:
        where, args = "name_key = ?", [name.casefold()]
        if tag_ids is not None:
            wanted = sorted({int(t) for t in tag_ids})
            where += f" AND tag_id IN ({','.join('?' * len(wanted)) or 'NULL'})"
            args += wanted
        return where, args

    def completions(self, name: str, tag_ids: Iterable[int] | None = None, limit: int = 100,
                    offset: int = 0) -> list[dict[str, Any]]:
        where, args = self._completion_filter(name, tag_ids)
        rows = self._db.execute(f"SELECT * FROM completions WHERE {where} ORDER BY at DESC LIMIT ? OFFSET ?",
                                (*args, limit, offset)).fetchall()
        return [dict(r) for r in rows]

    def completions_count(self, name: str, tag_ids: Iterable[int] | None = None) -> int:
        where, args = self._completion_filter(name, tag_ids)
        return int(self._db.execute(f"SELECT COUNT(*) FROM completions WHERE {where}", args).fetchone()[0])

    def completed_keys(self, name: str) -> set[tuple[int, str]]:
        return {(int(r[0]), str(r[1])) for r in self._db.execute(
            "SELECT task_id, period_key FROM completions WHERE name_key = ?", (name.casefold(),)).fetchall()}

    def save_progress(self, task_id: int, name: str, period_key: str, data: dict[str, Any]) -> None:
        with self._db:
            self._db.execute("INSERT INTO progress (task_id, name_key, period_key, data, updated) VALUES (?, ?, ?, ?, ?) "
                             "ON CONFLICT(task_id, name_key) DO UPDATE SET period_key = excluded.period_key, "
                             "data = excluded.data, updated = excluded.updated",
                             (task_id, name.casefold(), period_key, json.dumps(data), time.time()))

    def progress_of(self, name: str) -> dict[int, dict[str, Any]]:
        rows = self._db.execute("SELECT task_id, period_key, data, updated FROM progress WHERE name_key = ?",
                                (name.casefold(),)).fetchall()
        return {int(r[0]): {"period": r[1], "updated": r[3], **json.loads(r[2])} for r in rows}

    def baseline(self, task_id: int, name: str, period_key: str, index: int, value: float) -> float:
        """The value first seen in this period (stored on first call)."""
        key = name.casefold()
        row = self._db.execute("SELECT value FROM baselines WHERE task_id = ? AND name_key = ? AND period_key = ? "
                               "AND idx = ?", (task_id, key, period_key, index)).fetchone()
        if row is not None:
            return float(row[0])
        with self._db:
            self._db.execute("DELETE FROM baselines WHERE task_id = ? AND name_key = ? AND period_key != ?",
                             (task_id, key, period_key))
            self._db.execute("INSERT INTO baselines (task_id, name_key, period_key, idx, value) VALUES (?, ?, ?, ?, ?)",
                             (task_id, key, period_key, index, value))
        return value

    # ------------------------------------------------------------ reward commands waiting for a player / server

    def add_pending(self, task: dict[str, Any], name: str, server: str, commands: list[dict[str, Any]],
                    online: bool, error: str = "") -> None:
        with self._db:
            self._db.execute("INSERT INTO pending_commands (task_id, task_name, name_key, name, server, commands, online, "
                             "created, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (task["id"], task["name"], name.casefold(), name, server, json.dumps(commands, ensure_ascii=False),
                              int(online), time.time(), error[:300]))

    def pending(self, server: str | None = None) -> list[dict[str, Any]]:
        if server is None:
            rows = self._db.execute("SELECT * FROM pending_commands ORDER BY id").fetchall()
        else:
            rows = self._db.execute("SELECT * FROM pending_commands WHERE server = ? ORDER BY id", (server,)).fetchall()
        return [{**dict(r), "commands": json.loads(r["commands"])} for r in rows]

    def pending_done(self, pending_id: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM pending_commands WHERE id = ?", (pending_id,))

    def pending_failed(self, pending_id: int, error: str) -> None:
        with self._db:
            self._db.execute("UPDATE pending_commands SET tries = tries + 1, error = ? WHERE id = ?", (error[:300], pending_id))

    def purge_pending(self) -> int:
        with self._db:
            cursor = self._db.execute("DELETE FROM pending_commands WHERE created < ?", (time.time() - PENDING_DAYS * 86400,))
        return cursor.rowcount

    # ------------------------------------------------------------ parkour

    def add_parkour(self, name: str, server: str, course: str, time_ms: int, at: float) -> None:
        with self._db:
            self._db.execute("INSERT INTO parkour_events (at, name_key, server, course, time_ms) VALUES (?, ?, ?, ?, ?)",
                             (at, name.casefold(), server, course, time_ms))

    def parkour_count(self, name: str, course: str, since: float, servers: tuple[str, ...] = ()) -> int:
        sql = "SELECT COUNT(*) FROM parkour_events WHERE name_key = ? AND at >= ?"
        args: list[Any] = [name.casefold(), since]
        if course.lower() != "any":
            sql += " AND lower(course) = ?"
            args.append(course.lower())
        if servers:
            sql += f" AND server IN ({', '.join('?' for _ in servers)})"
            args += list(servers)
        return int(self._db.execute(sql, args).fetchone()[0])

    def purge_parkour(self, before: float) -> None:
        with self._db:
            self._db.execute("DELETE FROM parkour_events WHERE at < ?", (before,))
