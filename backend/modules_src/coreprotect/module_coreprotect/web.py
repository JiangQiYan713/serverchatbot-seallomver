"""The website extension: the CoreProtect widget (OPs of a server, elevated owners).

/api/ext/coreprotect/…
    GET  servers                      servers with CoreProtect and whether their plugin answers coreprotect.*
    GET  info?server=                 CoreProtect's version, worlds, the viewer's rights and in-game position
    POST lookup   {server, filter…}   one page of block changes
    POST rollback {server, filter…} · POST restore {server, filter…}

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
ACTIONS = ("break", "place", "interact", "kill")
DAY = 86400


class CoreProtectWeb:
    name = "coreprotect"
    script = "coreprotect.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "coreprotect_lookup", "title": "CoreProtect 记录", "tier": "op", "extras": ["owner"],
         "description": "按时间、玩家、方块、坐标半径查询 CoreProtect 的方块记录，按同样的条件回滚 / 恢复（需要 coreprotect.* 权限）",
         "min_w": 4, "min_h": 4, "w": 8, "h": 7,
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
                "maxRadius": self.module.options.max_radius}

    # ------------------------------------------------------------ requests

    def _server(self, viewer: Any, server: Any) -> str:
        server = str(server or "")
        match = next((s for s in self._servers(viewer) if s["id"] == server), None)
        if match is None:
            raise self._error(403, "你不是这台服务器的 OP，或它没有安装 CoreProtect")
        if not match["supported"]:
            raise self._error(409, "这台服务器的 MatrixChatBridge 插件太旧，请更新到 2.12.0-beta.14 以上")
        return server

    def _asker(self, viewer: Any) -> dict[str, Any]:
        return {"player": viewer.name, "owner": viewer.is_owner}

    def _filter(self, data: dict[str, Any], changing: bool) -> dict[str, Any]:
        options = self.module.options

        def names(key: str, pattern: re.Pattern[str], limit: int) -> list[str]:
            raw = data.get(key) or []
            if isinstance(raw, str):
                raw = raw.replace("，", ",").split(",")
            values = [str(v).strip() for v in raw if str(v).strip()]
            if len(values) > limit or not all(pattern.fullmatch(v.lower() if pattern is BLOCK else v) for v in values):
                raise self._error(400, f"{key} 无效")
            return [v.lower() for v in values] if pattern is BLOCK else values

        try:
            time = int(data.get("time") or 0)
            radius = int(data.get("radius") or 0)
        except (TypeError, ValueError) as error:
            raise self._error(400, "时间或半径无效") from error
        if time <= 0 or time > 3650 * DAY:
            raise self._error(400, "请选择时间范围")
        if not 0 <= radius <= options.max_radius:
            raise self._error(400, f"半径最多 {options.max_radius} 格")
        result: dict[str, Any] = {"time": time, "radius": radius, "users": names("users", USER, 20),
                                  "excludeUsers": names("excludeUsers", USER, 20), "blocks": names("blocks", BLOCK, 50),
                                  "excludeBlocks": names("excludeBlocks", BLOCK, 50)}
        actions = data.get("actions") or []
        if not isinstance(actions, list) or any(a not in ACTIONS for a in actions):
            raise self._error(400, "操作类型无效")
        result["actions"] = list(dict.fromkeys(actions))
        if radius:
            world = str(data.get("world") or "")
            if not WORLD.fullmatch(world):
                raise self._error(400, "请选择世界")
            try:
                result.update(world=world, x=int(data.get("x")), y=int(data.get("y", 64)), z=int(data.get("z")))
            except (TypeError, ValueError) as error:
                raise self._error(400, "坐标无效") from error
        if changing:
            if not result["users"] and not radius:
                raise self._error(400, "回滚 / 恢复必须指定玩家或半径，不能对整个服务器操作")
            if time > options.max_change_days * DAY:
                raise self._error(400, f"网页上回滚 / 恢复最多 {options.max_change_days} 天")
        return result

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
            server = self._server(viewer, query.get("server"))
            return await self._request(server, "coreprotect.info", self._asker(viewer), timeout=15)
        if path == "lookup" and method == "POST":
            server = self._server(viewer, data.get("server"))
            request = {**self._asker(viewer), **self._filter(data, False),
                       "page": max(0, int(data.get("page") or 0)), "perPage": 50}
            return await self._request(server, "coreprotect.lookup", request, timeout=60)
        if path in ("rollback", "restore") and method == "POST":
            server = self._server(viewer, data.get("server"))
            request = {**self._asker(viewer), **self._filter(data, True)}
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

