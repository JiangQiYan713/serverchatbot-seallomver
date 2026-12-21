"""JcoinModule: the check loop (task conditions of online players), balance
sync to every server (for %jcoin_value% / %jcoin_top%), and setup()."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from . import conditions as cond
from . import health as task_health
from .store import BalanceError, JcoinStore
from .tasks import (EXAMPLES, EXAMPLES_13, CommandsError, active_window, fill_commands, parse_commands, period_key,
                    period_start)

FEATURE = "jcoin"           # what a plugin that answers jcoin.* announces in hello.features
COMMANDS_FEATURE = "jcoin_commands"   # 2.3.0+ plugins: jcoin.commands (task reward commands)
DEFAULT_COIN = "J币"


@dataclass(frozen=True, slots=True)
class JcoinOptions:
    check_seconds: int = 60
    max_placeholders: int = 100
    sync_seconds: int = 300

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> JcoinOptions:
        tasks = raw.get("tasks") if isinstance(raw.get("tasks"), dict) else {}
        placeholders = raw.get("placeholders") if isinstance(raw.get("placeholders"), dict) else {}

        def number(section: dict[str, Any], key: str, default: int, low: int) -> int:
            value = section.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{key} 必须是整数")
            return max(low, value)

        return cls(number(tasks, "check_seconds", 60, 15), number(tasks, "max_placeholders", 100, 1),
                   number(placeholders, "sync_seconds", 300, 30))


class JcoinModule(BridgeModule):
    #: raised by spend() / grant() (余额不足, 超过上限); catch it as ``jcoin.BalanceError``
    BalanceError = BalanceError
    def __init__(self, context: ModuleContext, options: JcoinOptions):
        super().__init__(context)
        self.options = options
        self.store: JcoinStore | None = None
        self.web: Any = None
        self.server_errors: dict[str, str] = {}
        self.last_check: float = 0.0
        self._synced: dict[str, tuple[int, float]] = {}   # server → (version, time)
        self._version = 0
        self._sync_task: asyncio.Task[Any] | None = None
        self._rules: dict[int, tuple[float, cond.Rules | None, str]] = {}
        self._check_lock = asyncio.Lock()
        from app.util.schedule import resolve_timezone
        try:
            self.timezone = resolve_timezone(context.settings.timezone)
        except (ValueError, AttributeError):
            self.timezone = resolve_timezone("local")
        context.provide("jcoin", self)
        context.console_command("jcoin", self._console, "jcoin [check]  代币模块状态 / 立即检测任务")

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if self.context.service("website") is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        self.store = JcoinStore(self.context.data_dir / "jcoin.db")
        self._seed()
        self._migrate_servers()
        from .web import JcoinWeb
        self.web = JcoinWeb(self)
        self._register()
        self.context.spawn(self._loop())
        if self.minecraft() is None:
            self.context.logger.warning("没有加载 module_MCserver：任务不会被检测，游戏内变量不会更新。")

    async def stop(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if website is not None and hasattr(website, "off_visit"):
            website.off_visit(self.on_website_visit)
        if self.store is not None:
            self.store.close()
            self.store = None

    def _register(self) -> None:
        """(Again) after module_MCwebsite was reloaded: its service is then a new object."""
        website = self.context.service("website")
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)
        if website is not None and hasattr(website, "on_visit"):     # 1.7.0, module_MCwebsite 2.11.0-beta.7+
            website.on_visit(self.on_website_visit)

    def website_visits(self) -> bool:
        """Whether the website tells jcoin about logins (tasks ticked for the website can be checked)."""
        return hasattr(self.context.service("website"), "on_visit")

    def minecraft(self) -> Any | None:
        return self.context.service("minecraft")

    def _seed(self) -> None:
        """First start: the example tags and tasks (all disabled); 1.3 adds its examples once."""
        store = self.store
        assert store is not None
        if not store.setting("seeded"):
            self._seed_examples()
        if not store.setting("seeded_13"):
            for path, name, description, period, reward, text, dates, commands in EXAMPLES_13:
                parent = None
                for tag_name in path:
                    existing = next((t for t in store.tags() if t["name"].casefold() == tag_name.casefold() and t["parent_id"] == parent), None)
                    parent = existing["id"] if existing else store.add_tag(tag_name, parent)
                store.save_task(None, {"tag_id": parent, "name": name, "description": description, "period": period,
                                       "reward": reward, "reward_hidden": 0, "conditions": text, "enabled": 0, "sort": 0,
                                       "dates": dates, "commands": commands}, "示例")
            store.set_setting("seeded_13", True)

    def _migrate_servers(self) -> None:
        """jcoin 1.5.0: no ticked server used to mean "every server"; now it means none. Older tasks
        without ticks get, once, the servers of their ``server`` line, else every registered server."""
        store = self.store
        assert store is not None
        if store.setting("servers_explicit"):
            return
        every = sorted(s["serverId"] for s in self.known_servers() if s.get("role") != "proxy")
        for task in store.tasks():
            try:
                ticked = json.loads(task.get("servers") or "[]")
            except (TypeError, ValueError):
                ticked = []
            if ticked:
                continue
            rules, _error = self.rules(task)
            chosen = sorted(rules.servers) if rules is not None and rules.servers else every
            if chosen:
                store.set_task_servers(task["id"], json.dumps(chosen))
        store.set_setting("servers_explicit", True)
        self._rules.clear()

    def _seed_examples(self) -> None:
        store = self.store
        assert store is not None
        tags: dict[tuple[str, ...], int] = {}
        for path, name, description, period, reward, hidden, text in EXAMPLES:
            parent = None
            for depth in range(len(path)):
                key = path[:depth + 1]
                if key not in tags:
                    tags[key] = store.add_tag(key[-1], parent)
                parent = tags[key]
            store.save_task(None, {"tag_id": parent, "name": name, "description": description, "period": period,
                                   "reward": reward, "reward_hidden": int(hidden), "conditions": text,
                                   "enabled": 0, "sort": 0}, "示例")
        store.set_setting("seeded", True)

    # ------------------------------------------------------------ settings

    @property
    def coin_name(self) -> str:
        return str(self.store.setting("coin_name", DEFAULT_COIN)) if self.store else DEFAULT_COIN

    @property
    def tax_percent(self) -> float:
        return float(self.store.setting("tax_percent", 0)) if self.store else 0.0

    # ------------------------------------------------------------ for other modules (module_social)

    def spend(self, name: str, amount: int, kind: str, *, other: str = "", note: str = "") -> int:
        """Takes coins from a player (raises store.BalanceError, e.g. 余额不足)."""
        if self.store is None:
            raise ModuleError("代币模块没有运行")
        balance = self.store.spend(name, amount, kind, other=other, note=note)
        self.changed()
        return balance

    def grant(self, name: str, amount: int, kind: str, *, other: str = "", note: str = "") -> int:
        if self.store is None:
            raise ModuleError("代币模块没有运行")
        balance = self.store.grant(name, amount, kind, other=other, note=note)
        self.changed()
        return balance

    def balance(self, name: str) -> int:
        return self.store.balance(name) if self.store is not None else 0

    def tax_for(self, amount: int) -> int:
        """Rounded down: 10 % of 15 is 1."""
        return int(amount * round(self.tax_percent * 100) // 10000)

    def admins(self) -> set[str]:
        """Not ranked: OPs of the servers (reported by the plugins) and website owners."""
        website = self.context.service("website")
        owners = set(website.owners()) if website is not None else set()
        return {str(n).casefold() for n in (self.store.setting("operators", []) if self.store else [])} | owners

    def ranking(self) -> tuple[dict[str, tuple[str, int, int]], list[tuple[str, int]]]:
        """name_key → (name, balance, rank or 0 for admins), and the top 10 (admins left out).
        Equal balances share a rank (1, 2, 2, 4)."""
        admins = self.admins()
        players: dict[str, tuple[str, int, int]] = {}
        top: list[tuple[str, int]] = []
        rank, previous, position = 0, None, 0
        for name, balance in self.store.all_balances() if self.store else []:
            key = name.casefold()
            if key in admins:
                players[key] = (name, balance, 0)
                continue
            position += 1
            if balance != previous:
                rank, previous = position, balance
            players[key] = (name, balance, rank)
            if len(top) < 10:
                top.append((name, balance))
        return players, top

    def changed(self) -> None:
        """Balances or the coin name changed: push them to the servers soon."""
        self._version += 1
        if self._sync_task is None or self._sync_task.done():
            self._sync_task = self.context.spawn(self._sync_soon())

    async def _sync_soon(self) -> None:
        await asyncio.sleep(1)
        await self.sync_all(force=False)

    def _sync_payload(self) -> dict[str, Any]:
        players, top = self.ranking()
        return {"coin": self.coin_name,
                "players": {key: [name, balance, rank] for key, (name, balance, rank) in players.items()},
                "top": [[name, balance] for name, balance in top]}

    def jcoin_servers(self) -> list[dict[str, Any]]:
        minecraft = self.minecraft()
        if minecraft is None:
            return []
        return [s for s in minecraft.servers() if FEATURE in (s.get("features") or [])]

    def known_servers(self) -> list[dict[str, Any]]:
        """Every server the backend knows, connected or not (module_MCserver 1.6.0+; older: the
        connected ones): serverId, displayName, online. A task keeps an offline server's id; it is
        checked there again once the server is back."""
        minecraft = self.minecraft()
        if minecraft is None:
            return []
        if hasattr(minecraft, "known_servers"):
            return minecraft.known_servers()
        return [{**s, "online": True} for s in minecraft.servers()]

    async def sync_all(self, force: bool) -> None:
        minecraft = self.minecraft()
        if minecraft is None:
            return
        payload: dict[str, Any] | None = None
        now = time.time()
        for server in self.jcoin_servers():
            sid = server["serverId"]
            version, at = self._synced.get(sid, (-1, 0.0))
            if not force and version == self._version and now - at < self.options.sync_seconds:
                continue
            payload = payload or self._sync_payload()
            try:
                result = await minecraft.request(sid, "jcoin.sync", payload, timeout=15)
            except minecraft.RequestError as error:
                self.server_errors[sid] = str(error)
                continue
            self._synced[sid] = (self._version, now)
            self._remember_operators(result.get("operators"))

    def _remember_operators(self, raw: Any) -> None:
        if not isinstance(raw, list) or self.store is None:
            return
        names = sorted({str(n) for n in raw if isinstance(n, str)} | set(self.store.setting("operators", [])))
        if names != sorted(self.store.setting("operators", [])):
            self.store.set_setting("operators", names[:500])
            self._version += 1

    # ------------------------------------------------------------ task checks

    def rules(self, task: dict[str, Any]) -> tuple[cond.Rules | None, str]:
        """Parsed conditions (cached per task version) or (None, error)."""
        cached = self._rules.get(task["id"])
        if cached and cached[0] == task["updated"]:
            return cached[1], cached[2]
        try:
            parsed, error = cond.parse(task["conditions"]), ""
        except cond.ConditionError as problem:
            parsed, error = None, str(problem)
        self._rules[task["id"]] = (task["updated"], parsed, error)
        return parsed, error

    @staticmethod
    def ticked(task: dict[str, Any]) -> tuple[str, ...]:
        try:
            return tuple(str(s) for s in json.loads(task.get("servers") or "[]") if str(s))
        except (TypeError, ValueError):
            return ()

    @staticmethod
    def task_servers(task: dict[str, Any], rules: cond.Rules | None) -> tuple[str, ...]:
        """Where the task is checked: the servers ticked in the task, narrowed by a ``server``
        line in its conditions. jcoin 1.5.0: nothing ticked = no server (not every server);
        ("\0none",) = ticked, but nothing left after the ``server`` line."""
        try:
            chosen = tuple(str(s) for s in json.loads(task.get("servers") or "[]") if str(s))
        except (TypeError, ValueError):
            chosen = ()
        written = rules.servers if rules is not None else ()
        if chosen and written:     # the website is not a game server: a ``server`` line does not drop it
            return tuple(s for s in chosen if s in written or s == task_health.WEBSITE) or ("\0none",)
        return chosen

    def health(self, task: dict[str, Any], rules: cond.Rules | None = None, error: str = "") -> dict[str, Any]:
        """The dependency table and check state of a task (see health.py)."""
        if rules is None and not error:
            rules, error = self.rules(task)
        minecraft = self.minecraft()
        connected = minecraft.servers() if minecraft is not None else []
        return task_health.report(task, rules, error, self.task_servers(task, rules), connected, self.known_servers(),
                                  {"minecraft": minecraft is not None, "social": self.context.service("social") is not None,
                                   "website_visit": self.website_visits(),
                                   "combo": hasattr(self.context.service("website"), "combo_score")},
                                  rules.servers if rules is not None else ())

    def window(self, task: dict[str, Any], now: datetime) -> tuple[Any, Any] | None | bool:
        """A limited-time task's open window; True for ordinary tasks; None when closed today."""
        if not (task.get("dates") or "").strip():
            return True
        return active_window(task["dates"], now.date())

    async def _loop(self) -> None:
        while True:
            try:
                self._register()
                await self.check_all()
                await self.sync_all(force=False)
                if self.store is not None:
                    self.store.purge_parkour(time.time() - 40 * 86400)
                    self.store.purge_pending()
            except Exception:
                self.context.logger.exception("代币任务检测失败")
            await asyncio.sleep(self.options.check_seconds)

    async def check_all(self) -> dict[str, Any]:
        async with self._check_lock:
            completed: list[dict[str, Any]] = []
            for server in self.jcoin_servers():
                completed += await self._check_server(server)
            self.last_check = time.time()
            if completed:
                self.changed()
            return {"completed": completed, "errors": dict(self.server_errors)}

    async def on_website_visit(self, name: str) -> list[dict[str, Any]]:
        """1.7.0: a registered player logged in to the website or opened it: checks the tasks ticked for the
        website. Only the player's name is known there (%player_name%), no game server."""
        store = self.store
        if store is None or not name:
            return []
        completed = []
        async with self._check_lock:
            now = datetime.now(self.timezone)
            values = {placeholder: name for placeholder in task_health.WEBSITE_PLACEHOLDERS}
            for task in store.tasks(enabled_only=True):
                rules, _error = self.rules(task)
                if rules is None or self.window(task, now) is None:
                    continue
                if task_health.WEBSITE not in self.task_servers(task, rules) or not task_health.website_ready(rules):
                    continue
                done = self.evaluate(task, rules, name, values, {}, now, task_health.WEBSITE)
                if done is not None:
                    completed.append(done)
                    await self.reward_commands(task, name, task_health.WEBSITE)
        if completed:
            self.changed()
        return completed

    async def _check_server(self, server: dict[str, Any]) -> list[dict[str, Any]]:
        minecraft = self.minecraft()
        store = self.store
        if minecraft is None or store is None:
            return []
        sid = server["serverId"]
        tasks = []
        today = datetime.now(self.timezone)
        for task in store.tasks(enabled_only=True):
            rules, _error = self.rules(task)
            if rules is None or self.window(task, today) is None:
                continue
            # 1.5.0: only where it is ticked and the server has every plugin its conditions need
            if sid in self.task_servers(task, rules) and task_health.server_ready(rules, server):
                tasks.append((task, rules))
        placeholders = sorted({p for _t, r in tasks for p in r.placeholders()})[:self.options.max_placeholders]
        boards = sorted({b for _t, r in tasks for b in r.boards()})
        try:
            result = await minecraft.request(sid, "jcoin.check", {
                "placeholders": placeholders, "boards": [{"board": b, "type": t} for b, t in boards]}, timeout=20)
        except minecraft.RequestError as error:
            self.server_errors[sid] = str(error)
            return []
        self.server_errors.pop(sid, None)
        self._remember_operators(result.get("operators"))
        for event in result.get("events") or []:
            if isinstance(event, dict) and event.get("player") and event.get("course"):
                store.add_parkour(str(event["player"]), sid, str(event["course"])[:64],
                                  int(event.get("timeMs") or 0), float(event.get("at") or time.time() * 1000) / 1000)
        now = datetime.now(self.timezone)
        completed = []
        online = {str(p["name"]).casefold() for p in result.get("players") or [] if isinstance(p, dict) and p.get("name")}
        await self._flush_pending(server, online)
        for player in result.get("players") or []:
            if not isinstance(player, dict) or not player.get("name"):
                continue
            name = str(player["name"])
            values = player.get("placeholders") if isinstance(player.get("placeholders"), dict) else {}
            scores = player.get("boards") if isinstance(player.get("boards"), dict) else {}
            for task, rules in tasks:
                done = self.evaluate(task, rules, name, values, scores, now, sid)
                if done is not None:
                    completed.append(done)
                    await self._notify(sid, name, task, done["balance"])
                    await self.reward_commands(task, name, sid)
        return completed

    def evaluate(self, task: dict[str, Any], rules: cond.Rules, name: str, values: dict[str, Any],
                 scores: dict[str, Any], now: datetime, server: str) -> dict[str, Any] | None:
        """Updates the player's progress; completes the task when every condition holds."""
        store = self.store
        assert store is not None
        window = self.window(task, now)
        if window is None:
            return None
        window = None if window is True else window
        key = period_key(task["period"], now, window)
        if store.completed(task["id"], name, key):
            return None
        since = period_start(task["period"], now, window).timestamp()
        effective: list[Any] = []
        for index, condition in enumerate(rules.conditions):
            if condition.kind == "parkour_finish":
                raw: Any = store.parkour_count(name, condition.course, since, rules.servers)
            elif condition.kind == "team_contribute":
                social = self.context.service("social")
                raw = social.contributed(name, since) if social is not None else None
            elif condition.kind == "ajlb":
                raw = scores.get(f"{condition.board}|{condition.period}")
            elif condition.kind == "combo":
                website = self.context.service("website")
                raw = website.combo_score(condition.board, condition.period, name) \
                    if hasattr(website, "combo_score") else None
            else:
                raw = values.get(condition.placeholder)
                if raw is None or str(raw) == condition.placeholder:   # PlaceholderAPI could not answer
                    raw = None
            if rules.start == "period" and condition.kind in ("papi", "ajlb", "combo") and condition.numeric:
                current = cond.number(raw)
                raw = None if current is None else current - store.baseline(task["id"], name, key, index, current)
            effective.append(raw)
        done = all(cond.holds(c, v) for c, v in zip(rules.conditions, effective))
        store.save_progress(task["id"], name, key, cond.progress(rules, effective, done))
        if not done:
            return None
        balance = store.complete(task, name, key, server)
        if balance is None:
            return None
        self.context.logger.info("%s 完成任务「%s」，奖励 %d %s", name, task["name"], task["reward"], self.coin_name)
        return {"player": name, "task": task["name"], "reward": task["reward"], "balance": balance}

    async def _notify(self, server: str, name: str, task: dict[str, Any], balance: int) -> None:
        minecraft = self.minecraft()
        if minecraft is None:
            return
        reward = task["reward"]
        text = (f"&6[任务] &e完成「{task['name']}」" + (f"，{'获得' if reward > 0 else '扣除'} {abs(reward)} {self.coin_name}"
                                                    if reward else "") + f"&7（余额 {balance}）")
        try:
            await minecraft.request(server, "jcoin.notify", {"player": name, "message": text}, timeout=10)
        except minecraft.RequestError:
            pass

    # ------------------------------------------------------------ reward commands

    async def reward_commands(self, task: dict[str, Any], name: str, completed_on: str) -> None:
        """Sends the task's commands to its command server (default: where it was completed);
        kept for later when the player must be online and is not, or the server is away."""
        store = self.store
        if store is None or not (task.get("commands") or "").strip():
            return
        try:
            commands = parse_commands(task["commands"])
        except CommandsError as error:
            self.context.logger.warning("任务「%s」的奖励命令有误，没有执行：%s", task["name"], error)
            return
        if not commands:
            return
        server = task.get("command_server") or completed_on
        if server == task_health.WEBSITE:     # done on the website, no command server chosen: nowhere to run them
            self.context.logger.warning("任务「%s」在网站上完成，但没有选择执行奖励命令的服务器，命令没有执行（%s）",
                                        task["name"], name)
            return
        values = {"player": name, "task": task["name"], "server": server,
                  "date": datetime.now(self.timezone).strftime("%Y-%m-%d")}
        filled = fill_commands(commands, values)
        online = bool(task.get("command_online", 1))
        error = await self._send_commands(server, name, filled, online)
        if error is not None:
            store.add_pending(task, name, server, filled, online, error)

    async def _send_commands(self, server: str, name: str, commands: list[dict[str, Any]], online: bool) -> str | None:
        """None when done; otherwise why it has to wait."""
        minecraft = self.minecraft()
        if minecraft is None:
            return "没有加载 module_MCserver"
        known = next((s for s in minecraft.servers() if s["serverId"] == server), None)
        if known is None:
            return f"服务器 {server} 没有连接"
        if COMMANDS_FEATURE not in (known.get("features") or []):
            return f"{server} 的插件版本过旧（任务奖励命令需要 2.3.0+）"
        try:
            result = await minecraft.request(server, "jcoin.commands",
                                             {"player": name, "online": online, "commands": commands}, timeout=15)
        except minecraft.RequestError as error:
            return str(error)
        if online and not result.get("online"):
            return "等玩家上线"
        self.context.logger.info("任务奖励命令：%s 在 %s 执行了 %s 条", name, server, result.get("ran", 0))
        return None

    async def _flush_pending(self, server: dict[str, Any], online: set[str]) -> None:
        """Commands kept for this server: those waiting for a player who is now online,
        and those that could not be sent before."""
        store = self.store
        if store is None:
            return
        for item in store.pending(server["serverId"]):
            if item["online"] and item["name_key"] not in online:
                continue
            error = await self._send_commands(server["serverId"], item["name"], item["commands"], bool(item["online"]))
            if error is None:
                store.pending_done(item["id"])
            else:
                store.pending_failed(item["id"], error)

    # ------------------------------------------------------------ status

    def status_lines(self) -> list[str]:
        servers = self.jcoin_servers()
        lines = [f"代币：{self.coin_name}，税率 {self.tax_percent:g}%，"
                 f"{len(servers)} 台服务器支持任务检测" + (f"，上次检测 {time.strftime('%H:%M:%S', time.localtime(self.last_check))}"
                                                 if self.last_check else "")]
        for sid, error in self.server_errors.items():
            lines.append(f"代币检测 {sid}：{error}")
        return lines

    async def _console(self, args: str) -> None:
        if args.strip() == "check":
            result = await self.check_all()
            self.context.logger.info("检测完成：%d 个任务完成", len(result["completed"]))
            return
        for line in self.status_lines():
            self.context.logger.info("%s", line)


def setup(context: ModuleContext) -> JcoinModule:
    try:
        options = JcoinOptions.from_config(context.config or {})
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_jcoin.yml：{error}") from error
    return JcoinModule(context, options)
