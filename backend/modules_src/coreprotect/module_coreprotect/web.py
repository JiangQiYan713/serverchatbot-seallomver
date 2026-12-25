"""The website extension: the CoreProtect widget (OPs of a server, elevated owners).

/api/ext/coreprotect/…
    GET  servers                      servers with CoreProtect and whether their plugin answers coreprotect.*
    GET  info?server=                 CoreProtect's version, worlds, the viewer's rights and in-game position
    POST lookup   {server, filter…}   one page of one kind of records
    POST rollback {server, filter…} · POST restore {server, filter…}

1.1.0-beta.1: every kind of CoreProtect record (its ``a:``), see ``KINDS``: what each kind takes, which fields are
required (time always; a player for ``username``; world + x, y, z with a radius; a player or a radius for a
rollback / restore) and which may stay empty. A filter a kind does not take is an error, not ignored. The same
table goes to the browser, which shows 必填 / 可选 from it. Servers with a plugin before 2.12.0-beta.16 get the old
request (block / click / kill only).

The website lets OPs of that server (and elevated owners) in; the plugin then checks the account's
coreprotect.lookup / .rollback / .restore there (owners may do everything). A rollback / restore needs players or a
radius, at most ``max_change_days`` and ``max_radius``, one at a time per server, and goes into the audit log.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

USER = re.compile(r"#?[A-Za-z0-9_]{1,16}")
BLOCK = re.compile(r"(?:minecraft:)?[a-z0-9_]{1,64}")
WORLD = re.compile(r"[^\x00-\x1f/\\]{1,64}")
TEXT_MAX = 100
DAY = 86400

# kind → label, sub actions (none ticked = all), what include / exclude name (materials / entities / nothing),
# text: filter by what the message starts with, location: has a place, needs_user, change: rollback / restore
KINDS: dict[str, dict[str, Any]] = {
    "block": {"label": "方块破坏 / 放置", "actions": {"break": "破坏", "place": "放置"}, "filter": "materials", "change": True},
    "click": {"label": "交互（门、按钮、拉杆等）", "actions": {}, "filter": "materials"},
    "kill": {"label": "击杀 / 生成实体", "actions": {"kill": "击杀", "spawn": "生成"}, "filter": "entities", "change": True},
    "container": {"label": "容器存取", "actions": {"add": "放入", "remove": "取出"}, "filter": "materials"},
    "item": {"label": "物品", "actions": {
        "drop": "丢出", "pickup": "捡起", "add_ender": "放入末影箱", "remove_ender": "取出末影箱", "throw": "投掷",
        "shoot": "射出", "break": "用坏", "destroy": "销毁", "create": "制作", "sell": "卖出", "buy": "买入"}, "filter": "materials"},
    "inventory": {"label": "背包变动", "actions": {
        "block_place": "放置方块", "container_add": "放入容器", "container_remove": "从容器取出", "drop": "丢出",
        "pickup": "捡起", "add_ender": "放入末影箱", "remove_ender": "取出末影箱", "throw": "投掷", "shoot": "射出",
        "break": "用坏", "destroy": "销毁", "create": "制作", "sell": "卖出", "buy": "买入"}, "filter": "materials"},
    "chat": {"label": "聊天", "actions": {}, "text": True},
    "command": {"label": "命令", "actions": {}, "text": True},
    "session": {"label": "登录 / 退出", "actions": {"login": "登录", "logout": "退出"}},
    "sign": {"label": "告示牌", "actions": {}},
    "username": {"label": "改名记录", "actions": {}, "location": False, "needs_user": True},
}
for _kind in KINDS.values():
    _kind.setdefault("filter", "")
    _kind.setdefault("text", False)
    _kind.setdefault("location", True)
    _kind.setdefault("needs_user", False)
    _kind.setdefault("change", False)
del _kind
LEGACY_KINDS = ("block", "click", "kill")       # a plugin before 2.12.0-beta.16 / CoreProtect before CE 23


class CoreProtectWeb:
    name = "coreprotect"
    script = "coreprotect.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "coreprotect_lookup", "title": "CoreProtect 记录", "tier": "op", "extras": ["owner"],
         "description": "按时间、玩家、方块、坐标半径查询 CoreProtect 的方块记录，按同样的条件回滚 / 恢复（需要 coreprotect.* 权限）",
         "min_w": 3, "min_h": 4, "w": 8, "h": 7,
         "dependencies": {"modules": ["MCwebsite", "coreprotect", "MCserver"], "plugins": ["MatrixChatBridge", "CoreProtect"]}},
    ]

    def __init__(self, module: Any):
        self.module = module
        self._busy: set[str] = set()

    def _error(self, status: int, message: str) -> Exception:
        return self.module.context.service("website").Error(status, message)

    def _audit(self, viewer: Any, action: str, detail: dict[str, Any]) -> None:
        try:
            self.module.context.service("website").audit(viewer, action, detail=detail)
        except (AssertionError, AttributeError):      # module_MCwebsite without these audit types
            pass

    def _servers(self, viewer: Any) -> list[dict[str, Any]]:
        return [s for s in self.module.servers() if s["coreprotect"] and viewer.server_op(s["id"])]

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        if not viewer.is_op:
            raise self._error(403, "只有 OP 可以查看 CoreProtect 记录")
        return {"servers": self._servers(viewer), "maxChangeDays": self.module.options.max_change_days,
                "maxRadius": self.module.options.max_radius, "kinds": KINDS, "legacyKinds": list(LEGACY_KINDS),
                "me": viewer.name}

    # ------------------------------------------------------------ requests

    def _match(self, viewer: Any, server: Any) -> dict[str, Any]:
        server = str(server or "")
        match = next((s for s in self._servers(viewer) if s["id"] == server), None)
        if match is None:
            raise self._error(403, "你不是这台服务器的 OP，或它没有安装 CoreProtect")
        if not match["supported"]:
            raise self._error(409, "这台服务器的 MatrixChatBridge 插件太旧，请更新到 2.12.0-beta.14 以上")
        return match

    def _server(self, viewer: Any, server: Any) -> str:
        return self._match(viewer, server)["id"]

    def _asker(self, viewer: Any) -> dict[str, Any]:
        return {"player": viewer.name, "owner": viewer.is_owner}

    def _filter(self, data: dict[str, Any], changing: bool) -> dict[str, Any]:
        """The checked filter (see KINDS); every error names the field and what it needs."""
        options = self.module.options
        kind_name = str(data.get("kind") or "block")
        kind = KINDS.get(kind_name)
        if kind is None:
            raise self._error(400, f"未知的记录类型：{kind_name}")

        def names(key: str, pattern: re.Pattern[str], limit: int, label: str, lower: bool = False) -> list[str]:
            raw = data.get(key) or []
            if isinstance(raw, str):
                raw = raw.replace("，", ",").split(",")
            if not isinstance(raw, list):
                raise self._error(400, f"{label}格式不对")
            values = list(dict.fromkeys(str(v).strip().lower() if lower else str(v).strip() for v in raw if str(v).strip()))
            if len(values) > limit:
                raise self._error(400, f"{label}一次最多 {limit} 个")
            bad = [v for v in values if not pattern.fullmatch(v)]
            if bad:
                raise self._error(400, f"{label}无效：{bad[0]}")
            return values

        def integer(key: str, label: str) -> int:
            try:
                return int(data.get(key) or 0)
            except (TypeError, ValueError) as error:
                raise self._error(400, f"{label}必须是整数") from error

        time = integer("time", "时间")
        if time <= 0:
            raise self._error(400, "请选择时间范围（必填）")
        if time > 3650 * DAY:
            raise self._error(400, "时间最多 10 年")
        result: dict[str, Any] = {"kind": kind_name, "time": time,
                                  "users": names("users", USER, 20, "玩家"),
                                  "excludeUsers": names("excludeUsers", USER, 20, "排除的玩家")}
        if kind["needs_user"] and not result["users"]:
            raise self._error(400, f"查{kind['label']}必须填玩家")

        actions = data.get("actions") or []
        if not isinstance(actions, list) or any(a not in kind["actions"] for a in actions):
            raise self._error(400, f"{kind['label']}没有这种操作")
        result["actions"] = list(dict.fromkeys(actions))

        include = names("include", BLOCK, 50, "包含", lower=True)
        exclude = names("exclude", BLOCK, 50, "排除", lower=True)
        if (include or exclude) and not kind["filter"]:
            raise self._error(400, f"{kind['label']}不能按方块 / 物品 / 实体筛选")
        result.update(include=include, exclude=exclude)

        starts = [str(v).strip() for v in (data.get("textStarts") or []) if str(v).strip()]
        not_starts = [str(v).strip() for v in (data.get("textNotStarts") or []) if str(v).strip()]
        if (starts or not_starts) and not kind["text"]:
            raise self._error(400, "只有聊天 / 命令记录能按开头文字筛选")
        if len(starts) > 10 or len(not_starts) > 10:
            raise self._error(400, "开头文字一次最多 10 条")
        short = next((v for v in starts + not_starts if len(v) < 3 or len(v) > TEXT_MAX), None)
        if short is not None:
            raise self._error(400, f"开头文字至少 3 个字、最多 {TEXT_MAX} 个字：{short}")
        result.update(textStarts=starts, textNotStarts=not_starts)

        radius = integer("radius", "半径")
        world = str(data.get("world") or "").strip()
        if (radius or world) and not kind["location"]:
            raise self._error(400, f"{kind['label']}没有位置，不能按世界 / 半径筛选")
        if not 0 <= radius <= options.max_radius:
            raise self._error(400, f"半径最多 {options.max_radius} 格")
        result["radius"] = radius
        if world:
            if not WORLD.fullmatch(world):
                raise self._error(400, "世界名无效")
            result["world"] = world
        if radius:
            if not world:
                raise self._error(400, "填了半径就必须选世界")
            for axis in ("x", "y", "z"):
                value = data.get(axis)
                if value is None or str(value).strip() == "":
                    raise self._error(400, f"填了半径就必须填坐标 {axis}")
                try:
                    result[axis] = int(value)
                except (TypeError, ValueError) as error:
                    raise self._error(400, f"坐标 {axis} 必须是整数") from error

        if changing:
            if not kind["change"]:
                raise self._error(400, f"网页只能回滚 / 恢复方块和击杀记录（CoreProtect 的 API 只支持这些），{kind['label']}请在游戏里用 /co rollback")
            if "spawn" in result["actions"]:
                raise self._error(400, "生成记录不能回滚 / 恢复")
            if not result["users"] and not radius:
                raise self._error(400, "回滚 / 恢复必须指定玩家或半径，不能对整个服务器操作")
            if world and not radius:
                raise self._error(400, "回滚 / 恢复不能只按世界筛选，请填半径")
            if time > options.max_change_days * DAY:
                raise self._error(400, f"网页上回滚 / 恢复最多 {options.max_change_days} 天")
        return result

    def _for_plugin(self, match: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
        """A plugin before 2.12.0-beta.16 knows only block / click / kill as break / place / interact / kill."""
        if match.get("kinds"):
            return request
        kind = request["kind"]
        if kind not in LEGACY_KINDS:
            raise self._error(409, f"查{KINDS[kind]['label']}需要这台服务器的 MatrixChatBridge 插件 2.12.0-beta.16 以上")
        if request.get("world") and not request["radius"]:
            raise self._error(409, "按整个世界筛选需要插件 2.12.0-beta.16 以上（或填半径）")
        if kind == "kill" and (request["include"] or request["exclude"] or "spawn" in request["actions"]):
            raise self._error(409, "按实体筛选、查生成记录需要插件 2.12.0-beta.16 以上")
        legacy = {k: v for k, v in request.items()
                  if k not in ("kind", "actions", "include", "exclude", "textStarts", "textNotStarts")}
        legacy["actions"] = {"block": request["actions"] or ["break", "place"], "click": ["interact"], "kill": ["kill"]}[kind]
        legacy["blocks"], legacy["excludeBlocks"] = request["include"], request["exclude"]
        return legacy

    async def _request(self, server: str, action: str, data: dict[str, Any], timeout: float = 30) -> dict[str, Any]:
        try:
            return await self.module.request(server, action, data, timeout=timeout)
        except LookupError as error:
            raise self._error(502, str(error)) from error

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        if not viewer.is_op:
            raise self._error(403, "只有 OP 可以查看 CoreProtect 记录")
        if path == "servers" and method == "GET":
            return {"servers": self._servers(viewer)}
        if path == "info" and method == "GET":
            match = self._match(viewer, query.get("server"))
            info = await self._request(match["id"], "coreprotect.info", self._asker(viewer), timeout=15)
            if not match.get("kinds"):        # a plugin before 2.12.0-beta.16
                info = {**info, "kinds": list(LEGACY_KINDS), "changeKinds": ["block", "kill"], "oldPlugin": True}
            return info
        if path == "lookup" and method == "POST":
            match = self._match(viewer, data.get("server"))
            server = match["id"]
            try:
                page = max(0, int(data.get("page") or 0))
            except (TypeError, ValueError) as error:
                raise self._error(400, "页码无效") from error
            request = {**self._asker(viewer), **self._for_plugin(match, self._filter(data, False)), "page": page, "perPage": 50}
            result = await self._request(server, "coreprotect.lookup", request, timeout=60)
            return {"kind": request.get("kind", data.get("kind") or "block"), **result}
        if path in ("rollback", "restore") and method == "POST":
            match = self._match(viewer, data.get("server"))
            server = match["id"]
            request = {**self._asker(viewer), **self._for_plugin(match, self._filter(data, True))}
            if server in self._busy:
                raise self._error(409, "这台服务器上一次回滚 / 恢复还没有完成")
            self._busy.add(server)
            try:
                result = await self._request(server, f"coreprotect.{path}", request, timeout=600)
            finally:
                self._busy.discard(server)
            detail = {"server": server, **{k: v for k, v in request.items() if k not in ("player", "owner") and v not in ([], 0, "")},
                      "changed": result.get("changed", 0)}
            self._audit(viewer, f"coreprotect.{path}", detail)
            self.module.context.logger.info("%s 在 %s 用网页%s了 %s 处 CoreProtect 记录：%s", viewer.name, server,
                                            "恢复" if path == "restore" else "回滚", result.get("changed", 0), detail)
            return result
        raise self._error(404, "不支持")

