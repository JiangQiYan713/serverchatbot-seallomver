"""What jcoin adds to the website (through module_MCwebsite's "website" service):
the widgets 代币, 任务 and 代币管理, their API under /api/ext/jcoin/…, and the
代币余额 line of 账号信息."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import conditions as cond
from .health import WEBSITE, WEBSITE_NAME
from .store import MAX_BALANCE, MIN_BALANCE, BalanceError
from .tasks import (EXAMPLE_COMMANDS, PERIOD, CommandsError, DatesError, next_window, parse_commands, parse_dates,
                    period_key, period_name)

if TYPE_CHECKING:
    from .module import JcoinModule

PLAYER = re.compile(r"[A-Za-z0-9_.]{1,32}")
_TAG_NAME = re.compile(r"[^\x00-\x1f\x7f/\\<>]{1,24}")
_BRIDGE = "MatrixChatBridge"
# what players see of a task that cannot be checked now (reasons: 代币管理员 only)
PLAYER_STATES = {"ok": "", "partial": "", "waiting": "服务器未连接", "paused": "暂停检测", "noservers": "暂未开放",
                 "error": "暂停检测"}



def admin(viewer: Any) -> bool:
    """May manage coins: management.jcoin of module_MCwebsite 2.1.0+ (elevated
    owners, or OPs of any server when set to op); older websites: any OP."""
    can = getattr(viewer, "can", None)
    return bool(can("jcoin")) if callable(can) else bool(viewer.is_op)

class JcoinWeb:
    name = "jcoin"
    script = "jcoin.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "jcoin_coins", "title": "代币", "tier": "player", "description": "我的代币余额、排名、转账给其他玩家、收支记录",
         "min_w": 3, "min_h": 2, "w": 4, "h": 5,
         "dependencies": {"modules": ["MCwebsite", "jcoin"], "optional": ["MCserver", _BRIDGE, "PlaceholderAPI"]}},
        {"id": "jcoin_tasks", "title": "任务", "tier": "player", "description": "代币任务：进度、自动完成、完成历史（按标签筛选）",
         "min_w": 3, "min_h": 4, "w": 5, "h": 6,
         "dependencies": {"modules": ["MCwebsite", "jcoin", "MCserver"], "plugins": [_BRIDGE],
                          "optional": ["PlaceholderAPI", "ajLeaderboards", "Parkour"]}},
        {"id": "jcoin_admin", "title": "代币管理", "tier": "op", "area": "jcoin",
         "description": "代币名称、转账税率、修改玩家代币、任务标签和任务（条件、周期、奖励）",
         "min_w": 4, "min_h": 4, "w": 7, "h": 7,
         "dependencies": {"modules": ["MCwebsite", "jcoin"], "optional": ["MCserver", _BRIDGE]}},
    ]

    @property
    def version(self) -> str:
        """The module's version (shown in the example CSS header)."""
        return str(getattr(self.module.context, "version", "") or "")

    def __init__(self, module: JcoinModule):
        self.module = module

    @property
    def store(self):
        store = self.module.store
        if store is None:
            raise self._error(503, "代币模块没有运行")
        return store

    def _error(self, status: int, message: str) -> Exception:
        website = self.module.context.service("website")
        return website.Error(status, message) if website is not None else RuntimeError(message)

    def _audit(self, viewer: Any, action: str, target: str = "", detail: dict[str, Any] | None = None) -> None:
        website = self.module.context.service("website")
        if website is not None:
            website.audit(viewer, action, target=target, detail=detail)

    # ------------------------------------------------------------ website hooks

    async def account_rows(self, viewer: Any) -> list[tuple[str, str]]:
        if viewer.guest or self.module.store is None:
            return []
        return [("代币余额", f"{self.store.balance(viewer.name)} {self.module.coin_name}")]

    async def leaderboards(self, viewer: Any) -> list[dict[str, Any]]:
        """Web rankings for the leaderboard widget (module_MCwebsite 2.8.0+): every balance, ranked
        players first; admins are listed after them with score -1, shown as "不参与"."""
        if self.module.store is None:
            return []
        players, _top = self.module.ranking()
        ranked = sorted((p for p in players.values() if p[2]), key=lambda p: (p[2], p[0].casefold()))
        admins = sorted((p for p in players.values() if not p[2]), key=lambda p: p[0].casefold())
        rows = [{"position": rank, "name": name, "score": balance, "value": f"{balance:,}"}
                for name, balance, rank in ranked]
        rows += [{"position": 0, "name": name, "score": -1, "value": "不参与", "excluded": True}
                 for name, _balance, _rank in admins]
        return [{"board": "jcoin.balance", "label": f"{self.module.coin_name}排行",
                 "description": f"{self.module.coin_name}余额（管理员不参与排名）", "rows": rows}]

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        if widget_id == "jcoin_coins":
            return self._coins(viewer)
        if widget_id == "jcoin_tasks":
            return self._tasks_view(viewer, viewer.name)
        return self._admin_view()

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any],
                     query: dict[str, str]) -> dict[str, Any]:
        if viewer.guest:
            raise self._error(403, "游客不能使用代币")
        route = (method, path)
        try:
            if route == ("GET", "coins"):
                return self._coins(viewer)
            if route == ("POST", "transfer"):
                return await self._transfer(viewer, data)
            if route == ("GET", "tasks"):
                player = query.get("player") or viewer.name
                if player.casefold() != viewer.name.casefold() and not admin(viewer):
                    raise self._error(403, "只有代币管理员可以查看他人的任务历史")
                if not PLAYER.fullmatch(player):
                    raise self._error(400, "玩家名无效")
                return self._tasks_view(viewer, player)
            if route == ("GET", "history"):
                return self._history_page(viewer, query)
            if route == ("GET", "myledger"):
                return self._ledger_page(viewer.name, query)
            if not admin(viewer):
                raise self._error(403, "只有代币管理员（management.jcoin）可以管理代币")
            return await self._admin(method, path, viewer, data, query)
        except BalanceError as error:
            raise self._error(409, str(error)) from error

    # ------------------------------------------------------------ coins

    def _coins(self, viewer: Any) -> dict[str, Any]:
        players, top = self.module.ranking()
        key = viewer.name.casefold()
        entry = players.get(key)
        return {
            "name": viewer.name, "coin": self.module.coin_name, "taxPercent": self.module.tax_percent,
            "balance": self.store.balance(viewer.name), "rank": entry[2] if entry else None,
            "admin": key in self.module.admins(), "ranked": sum(1 for p in players.values() if p[2]),
            "top": [{"name": n, "balance": b} for n, b in top],
            "ledger": [self._ledger_row(r) for r in self.store.ledger(viewer.name, 10)],
            "ledgerTotal": self.store.ledger_count(viewer.name),
            "min": MIN_BALANCE, "max": MAX_BALANCE,
        }

    @staticmethod
    def _ledger_row(row: dict[str, Any]) -> dict[str, Any]:
        return {"at": int(row["at"] * 1000), "name": row.get("name") or row["name_key"], "delta": row["delta"],
                "balance": row["balance"], "kind": row["kind"], "other": row["other"], "note": row["note"],
                "actor": row["actor"]}

    async def _known_player(self, name: str) -> str | None:
        """The player's name as the game knows it, if the player exists."""
        known = self.store.known(name)
        if known:
            return known
        minecraft = self.module.minecraft()
        if minecraft is None:
            return None
        for server in minecraft.servers():
            try:
                info = await minecraft.request(server["serverId"], "web.player", {"player": name}, timeout=8)
            except minecraft.RequestError:
                continue
            if info.get("found"):
                return str(info.get("name") or name)
        return None

    async def _transfer(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        to = str(data.get("to", "")).strip()
        amount = data.get("amount")
        if not PLAYER.fullmatch(to):
            raise self._error(400, "请填写对方的游戏名")
        if to.casefold() == viewer.name.casefold():
            raise self._error(400, "不能转给自己")
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= MAX_BALANCE:
            raise self._error(400, "数量必须是正整数")
        recipient = await self._known_player(to)
        if recipient is None:
            raise self._error(404, f"找不到玩家 {to}（对方要在服务器里玩过）")
        tax = self.module.tax_for(amount)
        mine, _theirs = self.store.transfer(viewer.name, recipient, amount, tax)
        self.module.changed()
        return {"ok": True, "balance": mine, "tax": tax, "received": amount - tax, "to": recipient}

    # ------------------------------------------------------------ tasks

    def _tag_paths(self) -> dict[int, str]:
        tags = {t["id"]: t for t in self.store.tags()}
        paths: dict[int, str] = {}
        for tag_id in tags:
            parts, current, seen = [], tags.get(tag_id), set()
            while current is not None and current["id"] not in seen:
                seen.add(current["id"])
                parts.append(current["name"])
                current = tags.get(current["parent_id"])
            paths[tag_id] = " / ".join(reversed(parts))
        return paths

    def _tasks_view(self, viewer: Any, player: str) -> dict[str, Any]:
        store = self.store
        now = datetime.now(self.module.timezone)
        progress = store.progress_of(player)
        done = store.completed_keys(player)
        paths = self._tag_paths()
        tasks = []
        names = self._server_names()
        tabs = [{"id": s["serverId"], "name": s["displayName"]} for s in self.module.jcoin_servers()
                if s.get("role") != "proxy"]
        tab_ids = [t["id"] for t in tabs]
        for task in store.tasks(enabled_only=True):
            window = self.module.window(task, now)
            upcoming = None
            if window is None:      # a limited-time task outside its dates: only shown a week ahead
                upcoming = next_window(task["dates"], now.date(), 7)
                if upcoming is None:
                    continue
            limited = None if window is True else window
            key = period_key(task["period"], now, limited if limited else None)
            finished = (task["id"], key) in done
            saved = progress.get(task["id"])
            rules, _error = self.module.rules(task)
            state = self.module.health(task, rules, _error)
            ready = state["ready"]
            if finished:
                bar = {"current": 1, "target": 1, "hidden": True} if rules is None or rules.progress_condition() is None \
                    else {"current": 1, "target": 1, "hidden": False, "full": True}
            elif saved and saved.get("period") == key:
                bar = {k: saved.get(k) for k in ("current", "target", "hidden", "value")}
                bar["updated"] = int(saved["updated"] * 1000)
            else:
                bar = None   # not checked yet in this period
            tasks.append({
                "id": task["id"], "name": task["name"], "description": task["description"], "tag": task["tag_id"],
                "tagPath": paths.get(task["tag_id"], ""), "period": task["period"], "periodName": period_name(task["period"]),
                "reward": None if task["reward_hidden"] and not admin(viewer) else task["reward"],
                "rewardHidden": bool(task["reward_hidden"]), "done": finished, "progress": None if upcoming else bar,
                "servers": [names.get(s, s) for s in ready], "where": ready,
                # 1.5.0: "全服共通" is worked out now: checked on every server that checks tasks;
                # 1.7.0: a task checked on the website is for everyone, whatever server they play on
                "common": WEBSITE in ready or bool(ready) and bool(tab_ids) and set(tab_ids) <= set(ready),
                "website": WEBSITE in ready,
                "state": state["state"], "stateLabel": PLAYER_STATES.get(state["state"], ""),
                "reasons": [f"{i['sourceName']}：{i['text']}" for i in state["issues"]] if admin(viewer) else [],
                "limited": [d.isoformat() for d in limited] if limited else None,
                "startsIn": [d.isoformat() for d in upcoming] if upcoming else None,
            })
        history = [self._history_row(c, paths) for c in store.completions(player, limit=10)]
        return {"player": player, "self": player.casefold() == viewer.name.casefold(), "canViewOthers": admin(viewer),
                "coin": self.module.coin_name, "tags": store.tags(), "tasks": tasks, "history": history,
                "historyTotal": store.completions_count(player),
                "checkSeconds": self.module.options.check_seconds, "servers": tabs,
                "checking": bool(self.module.jcoin_servers())}

    def _server_names(self) -> dict[str, str]:
        minecraft = self.module.minecraft()
        names = {s["serverId"]: s["displayName"] for s in self.module.known_servers()} if minecraft is not None else {}
        return {**names, WEBSITE: "网站"}

    @staticmethod
    def _history_row(c: dict[str, Any], paths: dict[Any, str]) -> dict[str, Any]:
        return {"task": c["task_name"], "tag": c["tag_id"], "tagPath": paths.get(c["tag_id"], ""), "at": int(c["at"] * 1000),
                "reward": c["reward"], "period": c["period_key"], "server": c["server"]}

    def _paging(self, query: dict[str, str]) -> tuple[int, int]:
        try:
            return max(1, int(query.get("page") or 1)), min(100, max(1, int(query.get("size") or 20)))
        except ValueError as error:
            raise self._error(400, "页码或每页条数无效") from error

    def _history_page(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        """GET history?player= &page= &size= &tags=1,2: 完成历史 → 查看更多."""
        player = query.get("player") or viewer.name
        if player.casefold() != viewer.name.casefold() and not admin(viewer):
            raise self._error(403, "只有代币管理员可以查看他人的任务历史")
        if not PLAYER.fullmatch(player):
            raise self._error(400, "玩家名无效")
        page, size = self._paging(query)
        raw = query.get("tags", "")
        tags = [int(t) for t in raw.split(",") if t.strip().isdigit()] if raw else None
        paths = self._tag_paths()
        rows = self.store.completions(player, tags, limit=size, offset=(page - 1) * size)
        return {"rows": [self._history_row(c, paths) for c in rows], "total": self.store.completions_count(player, tags)}

    def _ledger_page(self, name: str | None, query: dict[str, str]) -> dict[str, Any]:
        page, size = self._paging(query)
        return {"rows": [self._ledger_row(r) for r in self.store.ledger(name, size, (page - 1) * size)],
                "total": self.store.ledger_count(name)}

    # ------------------------------------------------------------ admin

    def _admin_view(self) -> dict[str, Any]:
        store = self.store
        tasks = []
        for task in store.tasks():
            _rules, error = self.module.rules(task)
            tasks.append({**{k: task[k] for k in ("id", "name", "description", "period", "reward", "conditions",
                                                  "commands", "dates")},
                          "servers": json.loads(task.get("servers") or "[]"), "commandServer": task.get("command_server", ""),
                          "commandOnline": bool(task.get("command_online", 1)),
                          "tag": task["tag_id"], "rewardHidden": bool(task["reward_hidden"]), "enabled": bool(task["enabled"]),
                          "periodName": period_name(task["period"]), "error": error, "updatedBy": task["updated_by"],
                          "health": self.module.health(task),
                          "updated": int(task["updated"] * 1000)})
        minecraft = self.module.minecraft()
        connected = {s["serverId"]: s for s in (minecraft.servers() if minecraft is not None else [])}
        # offline servers too (with their names): a task that is only checked there keeps them
        servers = [{"id": s["serverId"], "name": s["displayName"], "online": s["serverId"] in connected,
                    "supported": "jcoin" in (connected.get(s["serverId"], {}).get("features") or []),
                    "error": self.module.server_errors.get(s["serverId"], "") if s["serverId"] in connected else "",
                    "lastSeen": s.get("lastSeen"),
                    "plugins": {k: v for k, v in (connected.get(s["serverId"], {}).get("integrations") or {}).items()
                                if k in ("PlaceholderAPI", "ajLeaderboards", "Parkour") and v}}
                   for s in self.module.known_servers()
                   if s.get("role") != "proxy"]   # a BungeeCord proxy has no per-server data to check
        return {"coin": self.module.coin_name, "taxPercent": self.module.tax_percent, "tags": store.tags(),
                "tasks": tasks, "balances": store.balances(limit=50),
                "ledger": [self._ledger_row(r) for r in store.ledger(None, 10)],
                "ledgerTotal": store.ledger_count(None),
                "servers": servers, "lastCheck": int(self.module.last_check * 1000) if self.module.last_check else None,
                # 1.7.0: the website as a place to check tasks (login / opening it), with module_MCwebsite 2.11.0-beta.7+
                "website": {"id": WEBSITE, "name": WEBSITE_NAME, "available": self.module.website_visits()},
                "admins": sorted(self.module.admins()), "min": MIN_BALANCE, "max": MAX_BALANCE,
                "example": EXAMPLE_CONDITIONS, "exampleCommands": EXAMPLE_COMMANDS,
                "pending": [{"player": p["name"], "task": p["task_name"], "server": p["server"], "online": bool(p["online"]),
                             "commands": len(p["commands"]), "error": p["error"], "created": int(p["created"] * 1000)}
                            for p in store.pending()][:100]}

    async def _admin(self, method: str, path: str, viewer: Any, data: dict[str, Any],
                     query: dict[str, str]) -> dict[str, Any]:
        store = self.store
        parts = path.split("/")
        if (method, path) == ("GET", "admin"):
            return self._admin_view()
        if (method, path) == ("PUT", "settings"):
            name = " ".join(str(data.get("coin", "")).split())
            tax = data.get("taxPercent")
            if not 1 <= len(name) <= 16 or not re.fullmatch(r"[^\x00-\x1f\x7f&§<>]+", name):
                raise self._error(400, "代币名称需要 1–16 个字符（不能有 & § < >）")
            if isinstance(tax, bool) or not isinstance(tax, (int, float)) or not 0 <= tax <= 100:
                raise self._error(400, "税率是 0–100 之间的数")
            store.set_setting("coin_name", name)
            store.set_setting("tax_percent", round(float(tax), 2))
            self._audit(viewer, "jcoin.settings", detail={"coin": name, "taxPercent": round(float(tax), 2)})
            self.module.changed()
            return {"ok": True, **self._admin_view()}
        if (method, path) == ("GET", "balances"):
            return {"balances": store.balances(query.get("q", "")[:32], 200)}
        if (method, path) == ("GET", "ledger"):
            name = query.get("name") or None
            if "page" in query:
                return self._ledger_page(name, query)
            return {"ledger": [self._ledger_row(r) for r in store.ledger(name, 10)], "total": store.ledger_count(name)}
        if (method, path) == ("PUT", "balance"):
            name = str(data.get("name", "")).strip()
            if not PLAYER.fullmatch(name):
                raise self._error(400, "玩家名无效")
            value, delta = data.get("value"), data.get("delta")
            for item in (value, delta):
                if item is not None and (isinstance(item, bool) or not isinstance(item, int)):
                    raise self._error(400, "数量必须是整数")
            if (value is None) == (delta is None):
                raise self._error(400, "请填写“设为”或“增减”其中一个")
            known = await self._known_player(name) or name
            new = store.admin_change(known, viewer.name, value=value, delta=delta, note=str(data.get("note", ""))[:100])
            self._audit(viewer, "jcoin.balance", target=known, detail={"value": value, "delta": delta, "balance": new})
            self.module.changed()
            return {"ok": True, "name": known, "balance": new}
        if (method, path) == ("POST", "tags"):
            tag_id = store.add_tag(self._tag_name(data), self._parent(data))
            self._audit(viewer, "jcoin.task", detail={"tag": tag_id, "name": data.get("name")})
            return {"ok": True, "id": tag_id, "tags": store.tags()}
        if len(parts) == 2 and parts[0] == "tags" and parts[1].isdigit():
            if method == "PATCH":
                store.rename_tag(int(parts[1]), self._tag_name(data))
            elif method == "DELETE":
                store.delete_tag(int(parts[1]))
            else:
                raise self._error(405, "不支持")
            self._audit(viewer, "jcoin.task", detail={"tag": int(parts[1]), "rename" if method == "PATCH" else "delete": data.get("name", True)})
            return {"ok": True, "tags": store.tags()}
        if (method, path) == ("POST", "validate"):
            try:
                rules = cond.parse(str(data.get("conditions", "")))
                commands = parse_commands(str(data.get("commands", "")))
                parse_dates(str(data.get("dates", "")))
            except (cond.ConditionError, CommandsError, DatesError) as error:
                return {"ok": False, "error": str(error)}
            return {"ok": True, "conditions": [c.describe() for c in rules.conditions], "servers": list(rules.servers),
                    "progress": "不显示" if rules.progress_condition() is None else f"第 {rules.progress_condition() + 1} 个条件",
                    "start": rules.start, "commands": len(commands)}
        if (method, path) == ("POST", "tasks/check"):
            return self._check_form(data)
        if (method, path) == ("POST", "tasks") or (len(parts) == 2 and parts[0] == "tasks" and parts[1].isdigit()):
            task_id = int(parts[1]) if len(parts) == 2 else None
            if task_id is not None and store.task(task_id) is None:
                raise self._error(404, "没有这个任务")
            if method == "DELETE" and task_id is not None:
                store.delete_task(task_id)
                self._audit(viewer, "jcoin.task", detail={"task": task_id, "delete": True})
                return {"ok": True}
            if (method == "PUT" and task_id is not None) or (method == "POST" and task_id is None):
                fields = self._task_fields(data)
                task_id = store.save_task(task_id, fields, viewer.name)
                self._audit(viewer, "jcoin.task", detail={"task": task_id, "name": fields["name"], "enabled": bool(fields["enabled"])})
                saved = store.task(task_id)
                return {"ok": True, "id": task_id, "health": self.module.health(saved) if saved else None}
            raise self._error(405, "不支持")
        if (method, path) == ("POST", "check"):
            result = await self.module.check_all()
            return {"ok": True, **result}
        raise self._error(404, "没有这个接口")

    def _check_form(self, data: dict[str, Any]) -> dict[str, Any]:
        """POST tasks/check: the dependency table of the task as it is in the editor (not saved)."""
        text = str(data.get("conditions", ""))[:4000]
        servers = data.get("servers") or []
        if not isinstance(servers, list):
            raise self._error(400, "启用的服务器无效")
        task = {"id": 0, "updated": -1, "conditions": text, "enabled": int(bool(data.get("enabled"))),
                "servers": json.dumps([str(x)[:64] for x in servers[:100] if isinstance(x, str)]),
                "commands": str(data.get("commands", "") or "")[:20000],
                "command_server": str(data.get("commandServer", "") or "")[:64]}
        try:
            rules, error = cond.parse(text), ""
        except cond.ConditionError as problem:
            rules, error = None, str(problem)
        return {"ok": True, "health": self.module.health(task, rules, error)}

    def _tag_name(self, data: dict[str, Any]) -> str:
        name = " ".join(str(data.get("name", "")).split())
        if not _TAG_NAME.fullmatch(name):
            raise self._error(400, "标签名需要 1–24 个字符（不能有 / \\ < >）")
        return name

    def _parent(self, data: dict[str, Any]) -> int | None:
        parent = data.get("parent")
        if parent is None:
            return None
        if isinstance(parent, bool) or not isinstance(parent, int):
            raise self._error(400, "上级标签无效")
        return parent

    def _task_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        name = " ".join(str(data.get("name", "")).split())
        if not 1 <= len(name) <= 40:
            raise self._error(400, "任务名称需要 1–40 个字符")
        period = str(data.get("period", ""))
        if not PERIOD.fullmatch(period):
            raise self._error(400, "刷新周期只能是 once / daily / weekly / monthly / hours:N")
        reward = data.get("reward")
        if isinstance(reward, bool) or not isinstance(reward, int) or not MIN_BALANCE <= reward <= MAX_BALANCE:
            raise self._error(400, "奖励必须是整数（可以是负数）")
        tag = data.get("tag")
        if tag is not None and (isinstance(tag, bool) or not isinstance(tag, int) or self.store.tag(tag) is None):
            raise self._error(400, "标签不存在")
        text = str(data.get("conditions", ""))
        if len(text) > 4000:
            raise self._error(400, "条件太长")
        enabled = bool(data.get("enabled"))
        try:
            cond.parse(text)
        except cond.ConditionError as error:
            if enabled:
                raise self._error(400, f"条件有误，不能启用：{error}") from error
        servers = data.get("servers") or []
        if not isinstance(servers, list) or len(servers) > 100 or \
                not all(isinstance(x, str) and (x == WEBSITE or re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", x)) for x in servers):
            raise self._error(400, "启用的服务器无效")
        commands = str(data.get("commands", "") or "")
        if len(commands) > 20000:
            raise self._error(400, "奖励命令太长")
        try:
            parse_commands(commands)
        except CommandsError as error:
            raise self._error(400, str(error)) from error
        command_server = str(data.get("commandServer", "") or "")
        if command_server and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", command_server):
            raise self._error(400, "执行命令的服务器无效")
        dates = str(data.get("dates", "") or "").strip()
        if len(dates) > 2000:
            raise self._error(400, "开放日期太长")
        try:
            parse_dates(dates)
        except DatesError as error:
            raise self._error(400, str(error)) from error
        return {"tag_id": tag, "name": name, "description": str(data.get("description", "")).strip()[:300],
                "period": period, "reward": reward, "reward_hidden": int(bool(data.get("rewardHidden"))),
                "conditions": text, "enabled": int(enabled), "sort": int(data.get("sort") or 0) if not isinstance(data.get("sort"), bool) else 0,
                "servers": json.dumps(sorted(set(servers))), "commands": commands, "command_server": command_server,
                "command_online": int(bool(data.get("commandOnline", True))), "dates": dates}


EXAMPLE_CONDITIONS = """# 每行一个条件或设置，全部条件同时满足时任务自动完成；# 后面是注释。只有代币管理员能看到这里。
# —— 条件 ——
# papi %变量% 比较符 值        PlaceholderAPI 变量（玩家在线的那台服务器上解析）
#     比较符：>= > <= < == != between（两个数） contains（包含文字）
papi %player_level% >= 15
# papi %player_world% == world_nether
# papi %vault_eco_balance% between 100 500
# ajlb 排行榜名 [周期] 比较符 数   ajLeaderboards 里这个玩家的分数，周期 alltime/hourly/daily/weekly/monthly/yearly
# ajlb statistic_time_played daily >= 36000        （tick：今天在线 30 分钟）
# combo 编号或名称 [周期] 比较符 数   多服运算排行榜（排行榜组件“多服运算”标签，需要 module_MCwebsite 2.10.0）里这个玩家的结果
# combo 3 weekly >= 100
# parkour finish 跑酷名|any [次数]   本周期内完成跑酷的次数（Parkour 插件）
# parkour finish any 1
# parkour best 跑酷名 <= 分:秒      Parkour 的个人最好成绩（%parkour_player_personal_best_<跑酷名>_milliseconds%）
# parkour best course1 <= 1:30
# team contribute >= 数     本周期内给自己的团队贡献的代币（需要 module_social）
# team contribute >= 500
# —— 设置 ——
# server 服务器ID …     只在这些服务器上检查（一般在上面的“启用的服务器”里勾选即可；两处都写时取交集）
# start 0               进度条起始值：目标 >= 15、起始 0、当前 2 → 显示 2/15
# start period          以本周期第一次检测到的值为起点，只算这个周期里增加的部分
# progress hidden       不显示进度（完成前 0/1，完成后 1/1）
# progress 2            进度条跟随第 2 个条件
start 0
"""

