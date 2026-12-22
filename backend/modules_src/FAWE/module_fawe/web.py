"""What module_FAWE adds to the website: the widgets 结构文件库 (a player's FAWE schematics: upload, download,
delete, 3D preview, editing blocks / biomes / entities and saving as a new file (1.1, plugin 2.12.0-beta.10+);
owners see every library) and 结构文件管理 (FAWE's state per server, the website's quotas,
security alerts), and their API under /api/ext/fawe/….

Who may use a library on a server: owners and that server's OPs always; a player their own library when FAWE lets
them use schematics there (worldedit.schematic.save / load / list; deleting: …delete), as the plugin reports while
they are online (remembered for when they are not). Other players' libraries and the shared folder: owners only.

Uploads are checked here (gzip / NBT limits, layout, command blocks and click commands) before the plugin writes
them; quotas: the stricter of the website's (per player) and FAWE's own per-player limits, checked again by the
plugin. Refused uploads that look deliberate are recorded silently as alerts for that server's OPs and owners.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import time
from collections import OrderedDict, deque
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .edit import EditError, apply, parse_plan
from .schem import Report, SchemError, inspect

if TYPE_CHECKING:
    from .module import FaweModule

_BRIDGE = "MatrixChatBridge"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SEGMENT = re.compile(r"[^\\/:*?\"<>|\x00-\x1f\x7f]{1,64}")
CHUNK = 32 * 1024
CACHE_BYTES = 128 * 1024 * 1024
ALERT_KINDS = {"bomb": "可疑文件（压缩炸弹 / 结构损坏）", "commands": "上传含命令的结构被拒绝",
               "forged": "越权或伪造的请求", "flood": "短时间内多次上传被拒绝"}


def file_name(name: str, sub_folders: bool = True) -> str:
    """Same rules as the plugin's SchemLibrary.checkName (checked there again)."""
    parts = name.split("/")
    if not name or len(name) > 200 or len(parts) > (4 if sub_folders else 1):
        raise ValueError("文件名无效")
    for part in parts:
        if not SEGMENT.fullmatch(part) or part[0] in ". " or part[-1] in ". ":
            raise ValueError("文件名无效")
    if not parts[-1].lower().endswith((".schem", ".schematic")):
        raise ValueError("只支持 .schem / .schematic 文件")
    return name


class FaweWeb:
    name = "fawe"
    script = "fawe.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "fawe_files", "title": "结构文件库", "tier": "player", "extras": ["owner"],
         "description": "FastAsyncWorldEdit 的结构文件（schem）：上传到自己的文件夹、下载、删除、3D 预览（owner 可以查看所有玩家的文件库）",
         "min_w": 4, "min_h": 4, "w": 6, "h": 6,
         "dependencies": {"modules": ["MCwebsite", "FAWE", "MCserver"], "plugins": [_BRIDGE, "FastAsyncWorldEdit"]}},
        {"id": "fawe_admin", "title": "结构文件管理", "tier": "op", "extras": ["owner"],
         "description": "各服务器的 FAWE 设置和限额、网页上传限额（owner）、可疑上传的安全提醒",
         "min_w": 4, "min_h": 4, "w": 6, "h": 6,
         "dependencies": {"modules": ["MCwebsite", "FAWE", "MCserver"], "plugins": [_BRIDGE, "FastAsyncWorldEdit"]}},
    ]

    def __init__(self, module: FaweModule):
        self.module = module
        self.upload_max_bytes = module.options.max_file_mb * 1024 * 1024
        self._cache: OrderedDict[tuple[Any, ...], bytes] = OrderedDict()
        self._reports: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
        self._uploads: dict[str, deque[float]] = {}
        self._refused: dict[str, deque[float]] = {}
        self._info: dict[str, tuple[float, dict[str, Any]]] = {}
        self._registries: dict[str, tuple[float, dict[str, Any]]] = {}

    @property
    def version(self) -> str:
        return str(getattr(self.module.context, "version", "") or "")

    @property
    def store(self):
        store = self.module.store
        if store is None:
            raise self._error(503, "结构文件模块没有运行")
        return store

    def _website(self) -> Any:
        return self.module.context.service("website")

    def _error(self, status: int, message: str) -> Exception:
        website = self._website()
        return website.Error(status, message) if website is not None else RuntimeError(message)

    def _audit(self, viewer: Any, action: str, target: str = "", detail: dict[str, Any] | None = None) -> None:
        website = self._website()
        try:
            if website is not None:
                website.audit(viewer, action, target=target, detail=detail)
        except Exception:     # an older module_MCwebsite without these actions: not recorded
            self.module.context.logger.debug("敏感操作记录失败：%s", action, exc_info=True)

    def _alert(self, viewer: Any, server: str, kind: str, detail: dict[str, Any]) -> None:
        """Recorded silently: the player only sees why their request failed, not that it was reported."""
        self.store.alert(server, viewer.name, kind, detail, getattr(viewer, "ip", ""))
        self.module.context.logger.warning("结构文件安全提醒（%s）：%s 在 %s：%s", ALERT_KINDS.get(kind, kind),
                                           viewer.name, server, detail)

    # ------------------------------------------------------------ widgets

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        servers = self.module.servers()
        if widget_id == "fawe_files":
            return {"servers": servers, "me": viewer.name, "owner": viewer.is_owner,
                    "maxFile": self.upload_max_bytes, "maxVolume": self.module.options.max_volume}
        visible = [s for s in servers if viewer.server_op(s["id"])]
        return {"servers": visible, "owner": viewer.is_owner, "manageQuotas": self._can_quota(viewer),
                "defaultQuota": self.store.default_quota(), "quotas": self.store.quotas(),
                "alerts": self._alerts(viewer), "kinds": ALERT_KINDS, "options": {
                    "maxFileMb": self.module.options.max_file_mb, "maxRawMb": self.module.options.max_raw_mb,
                    "maxVolume": self.module.options.max_volume, "refuseCommands": self.module.options.refuse_commands,
                    "uploadsPerHour": self.module.options.uploads_per_hour}}

    def _can_quota(self, viewer: Any) -> bool:
        can = getattr(viewer, "can", None)
        return bool(can("fawe")) if callable(can) else viewer.is_owner

    def _alerts(self, viewer: Any) -> list[dict[str, Any]]:
        if viewer.is_owner:
            return self.store.alerts(None)
        return self.store.alerts(set(viewer.ops))

    # ------------------------------------------------------------ API

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any],
                     query: dict[str, str]) -> Any:
        if viewer.guest:
            raise self._error(403, "游客不能使用结构文件库")
        route = (method, path)
        try:
            if route == ("GET", "status"):
                return await self._status(viewer, self._server(query))
            if route == ("GET", "icons"):
                icon_set = getattr(self._website(), "icon_set", None)     # module_MCwebsite 2.11.0-beta.9+
                return (await icon_set(self._server(query))) if callable(icon_set) else {}
            if route == ("GET", "library"):
                return await self._library(viewer, query)
            if route == ("GET", "libraries"):
                return await self._libraries(viewer, query)
            if route == ("GET", "file"):
                return await self._file(viewer, query)
            if route == ("GET", "info"):
                return await self._file_info(viewer, query)
            if route == ("POST", "upload"):
                return await self._upload(viewer, data, query)
            if route == ("GET", "registry"):
                return await self._registry(self._server(query, edit=True))
            if route == ("POST", "edit"):
                return await self._edit(viewer, data, query)
            if route == ("DELETE", "file"):
                return await self._delete(viewer, query)
            if route == ("PUT", "quotas"):
                return self._put_quotas(viewer, data)
            if route == ("DELETE", "quota"):
                return self._delete_quota(viewer, query)
            if route == ("POST", "alerts/seen"):
                return self._alert_seen(viewer, data, delete=False)
            if route == ("POST", "alerts/delete"):
                return self._alert_seen(viewer, data, delete=True)
        except LookupError as error:
            raise self._error(409, str(error)) from error
        raise self._error(404, "没有这个接口")

    # ------------------------------------------------------------ who / which library

    def _server(self, query: dict[str, str], edit: bool = False) -> str:
        server = query.get("server", "")
        known = {s["id"]: s for s in self.module.servers()}
        if server not in known:
            raise self._error(404, "这台服务器没有连接")
        if not known[server]["supported"]:
            raise self._error(409, "这台服务器的 MatrixChatBridge 插件版本过旧（结构文件库需要 2.12.0-beta.9+）")
        if not known[server]["fawe"]:
            raise self._error(409, "这台服务器没有安装 FastAsyncWorldEdit")
        if edit and not known[server].get("edit"):
            raise self._error(409, "这台服务器的 MatrixChatBridge 插件版本过旧（编辑结构文件需要 2.12.0-beta.10+）")
        return server

    def _target(self, viewer: Any, server: str, owner: str) -> tuple[dict[str, Any], bool]:
        """Plugin request data for a library, and whether it is the viewer's own."""
        if not owner:
            return {"player": viewer.name}, True
        if not viewer.is_owner:
            self._alert(viewer, server, "forged", {"request": "查看他人的结构文件库", "owner": owner[:64]})
            raise self._error(403, "只有 owner 可以查看其他玩家的结构文件库")
        if owner == "shared":
            return {"shared": True}, False
        if not UUID.fullmatch(owner):
            raise self._error(400, "文件库无效")
        return {"owner": owner}, False

    def _abilities(self, viewer: Any, server: str, own: bool, answer: dict[str, Any]) -> dict[str, Any]:
        """view / upload / delete for this library; remembers what the plugin said while the player was online."""
        if own and answer.get("online"):
            self.store.remember_access(server, viewer.name, str(answer.get("owner", "")),
                                       {"permissions": answer.get("permissions") or {}, "limit": answer.get("limit")})
        if viewer.server_op(server) or not own:     # not own: owners only (checked in _target)
            return {"view": True, "upload": True, "delete": True, "source": "op" if own else "owner"}
        permissions = answer.get("permissions") or {}
        source = "online"
        if not answer.get("online"):
            remembered = self.store.access(server, viewer.name)
            permissions = (remembered or {}).get("permissions") or {}
            source = "remembered" if remembered else "unknown"
        view = any(permissions.get(k) for k in ("save", "load", "list"))
        return {"view": view, "upload": bool(permissions.get("save")), "delete": bool(permissions.get("delete")),
                "source": source}

    def _denied(self, abilities: dict[str, Any], what: str) -> Exception:
        if abilities["source"] == "unknown":
            return self._error(403, "请先进入这台服务器一次（网页需要在你在线时确认你的 FAWE 权限）")
        return self._error(403, f"你在这台服务器上没有{what}结构文件的权限（FAWE）")

    def _quota(self, name: str) -> dict[str, int]:
        return self.store.quota(name)

    # ------------------------------------------------------------ reading

    async def _status(self, viewer: Any, server: str) -> dict[str, Any]:
        cached = self._info.get(server)
        if cached is None or time.monotonic() - cached[0] > 60:
            info = await self.module.request(server, "fawe.info", {})
            self._info[server] = (time.monotonic(), info)
        else:
            info = cached[1]
        return {"server": server, "info": info}

    async def _library(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        server = self._server(query)
        target, own = self._target(viewer, server, query.get("owner", ""))
        answer = await self.module.request(server, "fawe.list", target)
        abilities = self._abilities(viewer, server, own, answer)
        if not abilities["view"]:
            raise self._denied(abilities, "使用")
        quota = self._quota(answer.get("name") or viewer.name) if not target.get("shared") else {"sizeKb": -1, "files": -1}
        return {"server": server, "own": own, "shared": bool(target.get("shared")), "owner": answer.get("owner", ""),
                "name": answer.get("name", ""), "online": bool(answer.get("online")), "files": answer.get("files", []),
                "usage": answer.get("usage"), "faweLimit": answer.get("limit"), "faweLimitSource": answer.get("limitSource"),
                "webQuota": quota, "abilities": abilities}

    async def _libraries(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        server = self._server(query)
        if not viewer.is_owner:
            self._alert(viewer, server, "forged", {"request": "列出所有玩家的结构文件库"})
            raise self._error(403, "只有 owner 可以查看所有玩家的结构文件库")
        return await self.module.request(server, "fawe.owners", {})

    async def _read(self, server: str, target: dict[str, Any], name: str) -> tuple[bytes, int]:
        """The whole file (cached by size and time), chunk by chunk."""
        first = await self.module.request(server, "fawe.read", {**target, "name": name, "offset": 0, "length": CHUNK})
        size = int(first.get("size", 0))
        if size > self.upload_max_bytes:
            raise self._error(413, f"文件超过 {self.module.options.max_file_mb} MB，网页不能读取（游戏里照常可用）")
        key = (server, target.get("owner") or target.get("player", "").casefold() or "shared", name, size,
               int(first.get("modified", 0)))
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key], int(first.get("modified", 0))
        body = bytearray(base64.b64decode(first.get("data", "")))
        while len(body) < size:
            part = await self.module.request(server, "fawe.read", {**target, "name": name, "offset": len(body),
                                                                    "length": CHUNK})
            chunk = base64.b64decode(part.get("data", ""))
            if not chunk:
                break
            body += chunk
        data = bytes(body[:size])
        self._cache[key] = data
        while sum(len(v) for v in self._cache.values()) > CACHE_BYTES and len(self._cache) > 1:
            self._cache.popitem(last=False)
        return data, int(first.get("modified", 0))

    async def _checked(self, viewer: Any, query: dict[str, str]) -> tuple[str, dict[str, Any], bool, str]:
        server = self._server(query)
        target, own = self._target(viewer, server, query.get("owner", ""))
        try:
            name = file_name(query.get("name", ""))
        except ValueError as error:
            raise self._error(400, str(error)) from error
        if own and not viewer.server_op(server):
            answer = await self.module.request(server, "fawe.access", target)
            abilities = self._abilities(viewer, server, own, answer)
            if not abilities["view"]:
                raise self._denied(abilities, "使用")
        return server, target, own, name

    async def _file(self, viewer: Any, query: dict[str, str]) -> Any:
        server, target, own, name = await self._checked(viewer, query)
        data, _modified = await self._read(server, target, name)
        website = self._website()
        if query.get("download"):
            if not own:
                self._audit(viewer, "fawe.download", target=f"{server}:{query.get('owner')}:{name}")
            return website.File(data, "application/octet-stream", filename=name.rsplit("/", 1)[-1])
        return website.File(data, "application/octet-stream", cache_seconds=60)

    async def _file_info(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        server, target, _own, name = await self._checked(viewer, query)
        data, modified = await self._read(server, target, name)
        key = (hashlib.sha256(data).hexdigest(),)
        report = self._reports.get(key)
        if report is None:
            try:
                report = (await asyncio.to_thread(inspect, data, self.module.options.limits)).json()
            except SchemError as error:
                report = {"error": str(error)}
            self._reports[key] = report
            while len(self._reports) > 200:
                self._reports.popitem(last=False)
        return {"name": name, "size": len(data), "modified": modified, "report": report}

    # ------------------------------------------------------------ changing

    def _rate(self, viewer: Any) -> None:
        now = time.monotonic()
        recent = self._uploads.setdefault(viewer.name.casefold(), deque())
        while recent and now - recent[0] > 3600:
            recent.popleft()
        if len(recent) >= self.module.options.uploads_per_hour and not viewer.is_owner:
            raise self._error(429, "上传太频繁，请稍后再试")
        recent.append(now)

    def _refused_upload(self, viewer: Any, server: str, detail: dict[str, Any]) -> None:
        now = time.monotonic()
        recent = self._refused.setdefault(viewer.name.casefold(), deque())
        while recent and now - recent[0] > 600:
            recent.popleft()
        recent.append(now)
        if len(recent) == 5:
            self._alert(viewer, server, "flood", {"refused": len(recent), "minutes": 10, **detail})

    async def _upload(self, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        body = data.get("_body")
        if not isinstance(body, bytes):
            raise self._error(415, "请上传文件")
        server = self._server(query)
        target, own = self._target(viewer, server, query.get("owner", ""))
        if target.get("shared"):
            raise self._error(400, "网页不上传到公共文件夹：请选择一位玩家的文件库")
        raw_name = str(data.get("_name") or query.get("name") or "")
        try:
            name = file_name(raw_name, sub_folders=False)
        except ValueError as error:
            raise self._error(400, str(error)) from error
        self._rate(viewer)
        answer = await self.module.request(server, "fawe.access", target)
        abilities = self._abilities(viewer, server, own, answer)
        if not abilities["upload"]:
            raise self._denied(abilities, "上传")
        overwrite = query.get("overwrite") in ("1", "true")
        return await self._save(viewer, server, target, answer, name, body, overwrite)

    async def _save(self, viewer: Any, server: str, target: dict[str, Any], answer: dict[str, Any], name: str,
                    body: bytes, overwrite: bool, edited: dict[str, Any] | None = None) -> dict[str, Any]:
        """Checks a file (the same for uploads and edited files) and writes it through the plugin."""
        try:
            report: Report = await asyncio.to_thread(inspect, body, self.module.options.limits)
        except SchemError as error:
            if edited is not None:
                raise self._error(400, f"改好的文件没有通过检查：{error}") from error
            self._refused_upload(viewer, server, {"file": name, "reason": str(error)})
            if "压缩炸弹" in str(error) or "NBT" in str(error):
                self._alert(viewer, server, "bomb", {"file": name, "size": len(body), "reason": str(error)})
            raise self._error(400, f"文件没有通过检查：{error}") from error
        if report.danger and self.module.options.refuse_commands and not viewer.server_op(server):
            self._refused_upload(viewer, server, {"file": name, "reason": "；".join(report.danger)})
            self._alert(viewer, server, "commands", {"file": name, "size": len(body), "danger": report.danger,
                                                     **({"editedFrom": edited["editedFrom"]} if edited else {})})
            hint = "（可以在编辑里把这些方块换成别的、或删除这些实体）" if edited is not None else ""
            raise self._error(403, "文件含有命令（" + "；".join(report.danger) + "），只有本服 OP 可以上传" + hint)
        owner_name = answer.get("name") or viewer.name
        quota = self._quota(owner_name)
        begin = await self.module.request(server, "fawe.write.begin", {
            **target, "name": name, "size": len(body), "overwrite": overwrite, "quota": quota})
        token = begin["token"]
        try:
            for offset in range(0, len(body), CHUNK):
                await self.module.request(server, "fawe.write.chunk", {
                    "token": token, "offset": offset, "data": base64.b64encode(body[offset:offset + CHUNK]).decode()})
            done = await self.module.request(server, "fawe.write.end", {
                **target, "token": token, "sha256": hashlib.sha256(body).hexdigest(), "quota": quota})
        except LookupError:
            try:
                await self.module.request(server, "fawe.write.abort", {"token": token})
            except LookupError:
                pass
            raise
        self._audit(viewer, "fawe.upload", target=f"{server}:{owner_name}:{name}",
                    detail={"size": len(body), "format": report.format, "blocks": report.volume,
                            **({"danger": report.danger} if report.danger else {}), **(edited or {})})
        return {"ok": True, "name": done.get("name", name), "usage": done.get("usage"), "report": report.json()}

    # ------------------------------------------------------------ editing (2.12.0-beta.10+ plugins)

    async def _registry(self, server: str) -> dict[str, Any]:
        """The server's block and biome ids (for the editor's suggestions and for checking edits)."""
        cached = self._registries.get(server)
        if cached is None or time.monotonic() - cached[0] > 600:
            answer = await self.module.request(server, "fawe.registry", {}, timeout=30)
            cached = (time.monotonic(), {"blocks": sorted(str(b) for b in answer.get("blocks") or []),
                                         "biomes": sorted(str(b) for b in answer.get("biomes") or []),
                                         "entities": sorted(str(b) for b in answer.get("entities") or []),
                                         "properties": {str(k): [str(p) for p in v] for k, v in
                                                        (answer.get("properties") or {}).items() if isinstance(v, list)},
                                         "dataVersion": answer.get("dataVersion")})
            self._registries[server] = cached
        return cached[1]

    async def _edit(self, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        """Applies an edit plan to a file and saves the result (as a new file, or over it) in the same library;
        a file from the shared folder is saved into the viewer's own."""
        server = self._server(query, edit=True)
        _server, source, own, name = await self._checked(viewer, query)
        try:
            plan = parse_plan(data.get("plan"))
            save_as = file_name(str(data.get("saveAs") or ""), sub_folders=False)
        except (EditError, ValueError) as error:
            raise self._error(400, str(error)) from error
        if plan.empty:
            raise self._error(400, "没有要修改的内容")
        overwrite = bool(data.get("overwrite"))
        target, dest_own = (({"player": viewer.name}, True) if source.get("shared") else (source, own))
        self._rate(viewer)
        answer = await self.module.request(server, "fawe.access", target)
        abilities = self._abilities(viewer, server, dest_own, answer)
        if not abilities["upload"]:
            raise self._denied(abilities, "保存（上传）")
        original, _modified = await self._read(server, source, name)
        registry = await self._registry(server)
        properties = {k: frozenset(v) for k, v in registry["properties"].items()} if registry["properties"] else None
        try:
            edited, summary = await asyncio.to_thread(partial(apply, properties=properties), original, plan,
                                                      self.module.options.limits)
        except (EditError, SchemError) as error:
            raise self._error(400, f"不能编辑：{error}") from error
        added_blocks, added_biomes = sorted(summary.added_states), sorted(summary.added_biomes)
        if added_blocks or added_biomes:
            checked = await self.module.request(server, "fawe.validate",
                                                {"blocks": added_blocks, "biomes": added_biomes}, timeout=30)
            invalid = checked.get("invalid") or []
            if invalid:
                listed = "；".join(f"{i.get('value')}（{i.get('reason') or '无效'}）" for i in invalid[:10]
                                  if isinstance(i, dict))
                raise self._error(400, f"这台服务器不认识：{listed}")
        result = await self._save(viewer, server, target, answer, save_as, edited, overwrite,
                                  edited={"editedFrom": name, "changes": summary.json()})
        return {**result, "changes": summary.json()}

    async def _delete(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        server = self._server(query)
        target, own = self._target(viewer, server, query.get("owner", ""))
        try:
            name = file_name(query.get("name", ""))
        except ValueError as error:
            raise self._error(400, str(error)) from error
        answer = await self.module.request(server, "fawe.access", target)
        abilities = self._abilities(viewer, server, own, answer)
        if not abilities["delete"]:
            raise self._denied(abilities, "删除")
        done = await self.module.request(server, "fawe.delete", {**target, "name": name})
        self._audit(viewer, "fawe.delete", target=f"{server}:{answer.get('name') or 'shared'}:{name}")
        return {"ok": True, "usage": done.get("usage")}

    # ------------------------------------------------------------ quotas and alerts

    @staticmethod
    def _limit(value: Any, field: str, high: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < -1 or value > high:
            raise ValueError(f"{field}无效（-1 表示只用 FAWE 自己的限额）")
        return value

    def _put_quotas(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        if not self._can_quota(viewer):
            raise self._error(403, "只有 owner 可以修改上传限额")
        try:
            if "default" in data:
                default = data["default"] if isinstance(data["default"], dict) else {}
                self.store.set_default_quota(self._limit(default.get("sizeKb"), "容量", 100_000_000),
                                             self._limit(default.get("files"), "文件数", 1_000_000))
            if "player" in data:
                player = str(data.get("player") or "")
                if not re.fullmatch(r"[A-Za-z0-9_.]{1,32}", player):
                    raise ValueError("玩家名无效")
                self.store.set_quota(player, self._limit(data.get("sizeKb"), "容量", 100_000_000),
                                     self._limit(data.get("files"), "文件数", 1_000_000), viewer.name)
        except ValueError as error:
            raise self._error(400, str(error)) from error
        self._audit(viewer, "fawe.quota", target=str(data.get("player") or "默认"), detail={
            k: v for k, v in data.items() if k in ("default", "sizeKb", "files")})
        return {"ok": True, "defaultQuota": self.store.default_quota(), "quotas": self.store.quotas()}

    def _delete_quota(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        if not self._can_quota(viewer):
            raise self._error(403, "只有 owner 可以修改上传限额")
        player = query.get("player", "")
        if self.store.remove_quota(player):
            self._audit(viewer, "fawe.quota", target=player, detail={"removed": True})
        return {"ok": True, "quotas": self.store.quotas()}

    def _alert_seen(self, viewer: Any, data: dict[str, Any], *, delete: bool) -> dict[str, Any]:
        ids = data.get("ids") if isinstance(data.get("ids"), list) else []
        for raw in ids[:500]:
            if isinstance(raw, bool) or not isinstance(raw, int):
                continue
            server = self.store.alert_server(raw)
            if server is None or not viewer.server_op(server):
                continue
            if delete:
                if not viewer.is_owner:
                    raise self._error(403, "只有 owner 可以删除安全提醒")
                self.store.delete_alert(raw)
            else:
                self.store.mark_seen(raw)
        if delete:
            self._audit(viewer, "fawe.alert", detail={"deleted": len(ids)})
        return {"ok": True, "alerts": self._alerts(viewer)}
