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

1.2: an upload is a job the page follows (``GET upload/job``: how far inflating got). Players without OP: what
they may not place (command blocks, bedrock…, click commands) is taken out and the rest saved, silently reported
(``command_policy: strip``). A file inflating past ``max_raw_mb``: inflating stops, OPs / owners are told, the
player and every IP they used are locked out of uploading (only owners lift it) and the page keeps showing a
growing count; later uploads only hear that the file queue is busy.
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

from .edit import EditError, apply, parse_plan, strip_plan
from .schem import BombError, Report, SchemError, inspect

if TYPE_CHECKING:
    from .module import FaweModule

_BRIDGE = "MatrixChatBridge"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
BLOCK_ID = re.compile(r"[a-z0-9_.-]{1,64}:[a-z0-9_./-]{1,128}")
SEGMENT = re.compile(r"[^\\/:*?\"<>|\x00-\x1f\x7f]{1,64}")
CHUNK = 32 * 1024
CACHE_BYTES = 128 * 1024 * 1024
ALERT_KINDS = {"bomb": "可疑文件（压缩炸弹 / 结构损坏）", "commands": "上传含命令的结构被拒绝",
               "forged": "越权或伪造的请求", "flood": "短时间内多次上传被拒绝",
               "stripped": "上传含越权内容（已去掉，只保存了合法的部分）",
               "locked": "压缩炸弹：已停止解压，锁定这位玩家和他的 IP 的上传"}
COMMAND_ENTITIES = frozenset({"minecraft:command_block_minecart"})
BUSY = "服务器文件处理队列正忙，请稍后再试"
JOB_SECONDS = 6 * 3600


class _Bomb(Exception):
    """Inflating went past the limit (the upload job then pretends to go on)."""

    def __init__(self, read: int, inflated: int):
        super().__init__("bomb")
        self.read = read
        self.inflated = inflated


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
         "min_w": 3, "min_h": 4, "w": 6, "h": 6,
         "dependencies": {"modules": ["MCwebsite", "FAWE", "MCserver"], "plugins": [_BRIDGE, "FastAsyncWorldEdit"]}},
        {"id": "fawe_admin", "title": "结构文件管理", "tier": "op", "extras": ["owner"],
         "description": "各服务器的 FAWE 设置和限额、网页上传限额（owner）、可疑上传的安全提醒",
         "min_w": 3, "min_h": 3, "w": 6, "h": 6,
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
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._ips_seen: dict[tuple[str, str], float] = {}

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
                "alerts": self._alerts(viewer), "kinds": ALERT_KINDS, "locks": self._locks(viewer), "options": {
                    "maxFileMb": self.module.options.max_file_mb, "maxRawMb": self.module.options.max_raw_mb,
                    "maxVolume": self.module.options.max_volume, "refuseCommands": self.module.options.refuse_commands,
                    "commandPolicy": self.module.options.command_policy,
                    "stripBlocks": sorted(self.module.options.strip_blocks),
                    "uploadsPerHour": self.module.options.uploads_per_hour}}

    def _locks(self, viewer: Any) -> list[dict[str, Any]]:
        """Upload locks: owners see all, OPs those from their servers without the IPs (only owners lift them)."""
        locks = self.store.locks()
        if viewer.is_owner:
            return locks
        return [{**lock, "ips": [], "ipCount": len(lock["ips"])} for lock in locks if viewer.server_op(lock["server"])]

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
        self._seen(viewer)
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
            if route == ("GET", "job"):
                return self._job(viewer, query)
            if route == ("DELETE", "job"):
                return self._cancel_job(viewer, query)
            if route == ("POST", "textures"):
                return await self._textures(viewer, data, query)
            if route == ("POST", "locks/remove"):
                return self._unlock(viewer, data)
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

    # ------------------------------------------------------------ IPs and upload locks (1.2)

    def _seen(self, viewer: Any) -> None:
        """Remembers which IPs a player used the library from (written at most once an hour per IP)."""
        ip = str(getattr(viewer, "ip", "") or "")
        key = (viewer.name.casefold(), ip)
        now = time.monotonic()
        if ip and now - self._ips_seen.get(key, -1e9) > 3600:
            self._ips_seen[key] = now
            self.store.record_ip(viewer.name, ip)

    def _known_ips(self, viewer: Any) -> list[str]:
        ips = [str(getattr(viewer, "ip", "") or "")] + self.store.ips(viewer.name)
        known = getattr(self._website(), "known_ips", None)     # module_MCwebsite 2.12.0-beta.11+: logins
        if callable(known):
            try:
                ips += [str(ip) for ip in known(viewer.name)]
            except Exception:
                self.module.context.logger.debug("读取 %s 的登录 IP 失败", viewer.name, exc_info=True)
        return list(dict.fromkeys(ip for ip in ips if ip))

    def _check_lock(self, viewer: Any) -> None:
        """Locked players and IPs only hear that the queue is busy (not that they were caught)."""
        if viewer.is_owner:
            return
        if self.store.locked(viewer.name, str(getattr(viewer, "ip", "") or "")) is not None:
            raise self._error(503, BUSY)

    def _lock_bomb(self, viewer: Any, server: str, name: str, size: int, read: int, inflated: int) -> None:
        detail = {"file": name, "size": size, "inflatedMb": inflated // (1024 * 1024),
                  "limitMb": self.module.options.max_raw_mb}
        if viewer.is_owner:     # an owner is not locked out of their own website
            self._alert(viewer, server, "bomb", detail)
            return
        ips = self._known_ips(viewer)
        self.store.lock(viewer.name, ips, server, "bomb", detail)
        self._alert(viewer, server, "locked", {**detail, "ips": ips})

    def _unlock(self, viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        if not viewer.is_owner:
            raise self._error(403, "只有 owner 可以解除上传锁定")
        lock_id = data.get("id")
        if isinstance(lock_id, bool) or not isinstance(lock_id, int):
            raise self._error(400, "锁定无效")
        if self.store.unlock(lock_id):
            self._audit(viewer, "fawe.unlock", target=str(lock_id))
        return {"ok": True, "locks": self._locks(viewer)}

    # ------------------------------------------------------------ upload jobs (1.2)

    def _job(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        self._expire_jobs()
        job = self._jobs.get(query.get("id", ""))
        if job is None or job["player"] != viewer.name.casefold():
            raise self._error(503, BUSY)
        if job.get("fake"):
            # inflating "goes on": a count that keeps growing, a share that creeps towards (never reaches) the end
            fake = job["fake"]
            elapsed = max(0.0, time.monotonic() - fake["at"])
            share = fake["share"] + (0.995 - fake["share"]) * (1 - 2.718281828 ** (-elapsed / 900))
            return {"state": "inflate", "read": int(job["total"] * share), "total": job["total"],
                    "inflated": fake["inflated"] + int(elapsed * fake["rate"])}
        answer = {"state": job["state"], "read": job["read"], "total": job["total"], "inflated": job["inflated"],
                  "kind": job["kind"]}
        if job["state"] == "done":
            answer["result"] = job["result"]
        elif job["state"] == "error":
            answer["error"] = job["error"]
            answer["status"] = job["status"]
        return answer

    def _cancel_job(self, viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        job = self._jobs.get(query.get("id", ""))
        if job is not None and job["player"] == viewer.name.casefold() and job["kind"] == "textures":
            job["cancel"] = True
            task = job.get("task")
            if task is not None and job["state"] == "download":
                task.cancel()
        return {"ok": True}

    def _expire_jobs(self) -> None:
        now = time.monotonic()
        for key in [k for k, job in self._jobs.items() if now - job["started"] > JOB_SECONDS]:
            del self._jobs[key]

    def _start_job(self, viewer: Any, size: int, work: Any, kind: str = "upload") -> dict[str, Any]:
        self._expire_jobs()
        running = [j for j in self._jobs.values() if j["player"] == viewer.name.casefold() and j["kind"] == kind
                   and j["state"] in ("inflate", "check", "save", "download", "resolve") and not j.get("fake")]
        if len(running) >= 3:
            raise self._error(429, "同时进行的任务太多，请稍后再试")
        key = base64.urlsafe_b64encode(hashlib.sha256(f"{time.time_ns()}{id(work)}{viewer.name}".encode()
                                                      + bytes(8)).digest()[:12]).decode()
        job = {"player": viewer.name.casefold(), "state": "inflate" if kind == "upload" else "resolve", "read": 0,
               "total": size, "inflated": 0, "started": time.monotonic(), "result": None, "error": "", "status": 0,
               "kind": kind}

        async def run() -> None:
            try:
                job["result"] = await work(job)
                job["state"] = "done"
            except asyncio.CancelledError:
                job["state"] = "cancelled"
            except _Bomb as bomb:
                job["fake"] = {"at": time.monotonic(), "inflated": bomb.inflated, "rate": 23 * 1024 * 1024,
                               "share": min(0.95, bomb.read / max(1, job["total"]))}
            except Exception as error:     # noqa: BLE001 — shown to the player like a refused request
                if job.get("cancel"):
                    job["state"] = "cancelled"
                    return
                job["state"] = "error"
                job["status"] = int(getattr(error, "status", 0) or 400)
                job["error"] = str(getattr(error, "message", "") or error) or "上传失败"
                if not hasattr(error, "status") and not isinstance(error, LookupError):
                    self.module.context.logger.warning("结构文件上传失败", exc_info=True)

        task = asyncio.create_task(run())
        job["task"] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        self._jobs[key] = job
        return {"job": key, "total": size}

    # ------------------------------------------------------------ textured preview (1.2, module_MCwebsite 2.11.0-beta.10+)

    async def _textures(self, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        """The faces of a schematic's blocks in this server's resource packs (over vanilla), as an atlas; a job
        the page follows (downloading the textures may take a while) and may cancel."""
        server = self._server(query)
        helper = getattr(self._website(), "block_textures", None)
        if not callable(helper):
            raise self._error(409, "需要 module_MCwebsite 2.11.0-beta.10+ 才能用材质包渲染")
        blocks = data.get("blocks")
        if (not isinstance(blocks, list) or not blocks or len(blocks) > 5000
                or not all(isinstance(b, str) and BLOCK_ID.fullmatch(b) for b in blocks)):
            raise self._error(400, "方块列表无效")
        ids = sorted(set(blocks))

        async def work(job: dict[str, Any]) -> dict[str, Any]:
            def progress(done: int, total: int) -> bool:
                job["state"], job["read"], job["total"] = "resolve", done, total
                return not job.get("cancel")
            for _ in range(300):        # downloading the client jar / packs: up to 10 minutes
                answer = await helper(server, ids, progress)
                status = answer.get("status")
                if status == "就绪":
                    return {"tile": answer["tile"], "columns": answer["columns"], "rows": answer["rows"],
                            "png": base64.b64encode(answer["png"]).decode(), "blocks": answer["blocks"],
                            "missing": answer["missing"], "packs": answer.get("packs") or [],
                            "version": answer.get("version", "")}
                if status == "失败":
                    raise self._error(502, f"材质不可用：{answer.get('error') or '下载失败'}")
                job["state"] = "download"
                await asyncio.sleep(2)
            raise self._error(504, "材质下载太久，请稍后再试")
        return self._start_job(viewer, len(ids), work, kind="textures")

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
        self._check_lock(viewer)
        self._rate(viewer)
        answer = await self.module.request(server, "fawe.access", target)
        abilities = self._abilities(viewer, server, own, answer)
        if not abilities["upload"]:
            raise self._denied(abilities, "上传")
        overwrite = query.get("overwrite") in ("1", "true")
        if query.get("job") not in ("1", "true"):     # an older page: answered when done
            return await self._save(viewer, server, target, answer, name, body, overwrite)

        async def work(job: dict[str, Any]) -> dict[str, Any]:
            return await self._save(viewer, server, target, answer, name, body, overwrite, job=job)
        return self._start_job(viewer, len(body), work)

    async def _save(self, viewer: Any, server: str, target: dict[str, Any], answer: dict[str, Any], name: str,
                    body: bytes, overwrite: bool, edited: dict[str, Any] | None = None,
                    job: dict[str, Any] | None = None) -> dict[str, Any]:
        """Checks a file (the same for uploads and edited files) and writes it through the plugin. job: an
        upload job (how far inflating got)."""
        progress = None
        if job is not None:
            def progress(read: int, inflated: int) -> None:
                job["read"], job["inflated"] = read, inflated
        try:
            report: Report = await asyncio.to_thread(inspect, body, self.module.options.limits, progress)
        except SchemError as error:
            if edited is not None:
                raise self._error(400, f"改好的文件没有通过检查：{error}") from error
            if isinstance(error, BombError) and job is not None:
                self._lock_bomb(viewer, server, name, len(body), job["read"], job["inflated"])
                raise _Bomb(job["read"], job["inflated"]) from error
            self._refused_upload(viewer, server, {"file": name, "reason": str(error)})
            if "压缩炸弹" in str(error) or "NBT" in str(error):
                self._alert(viewer, server, "bomb", {"file": name, "size": len(body), "reason": str(error)})
            raise self._error(400, f"文件没有通过检查：{error}") from error
        if job is not None:
            job["state"] = "check"
        stripped: dict[str, Any] | None = None
        policy = self.module.options.command_policy
        strip = report.ids & self.module.options.strip_blocks
        if policy != "allow" and not viewer.server_op(server) and (report.danger or strip):
            if policy == "strip" and report.format != "mcedit":
                body, report, stripped = await self._strip(viewer, server, name, body, report, strip, edited)
            elif report.danger:
                self._refused_upload(viewer, server, {"file": name, "reason": "；".join(report.danger)})
                self._alert(viewer, server, "commands", {"file": name, "size": len(body), "danger": report.danger,
                                                         **({"editedFrom": edited["editedFrom"]} if edited else {})})
                hint = "（可以在编辑里把这些方块换成别的、或删除这些实体）" if edited is not None else ""
                raise self._error(403, "文件含有命令（" + "；".join(report.danger) + "），只有本服 OP 可以上传" + hint)
        if job is not None:
            job["state"] = "save"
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
                            **({"danger": report.danger} if report.danger else {}),
                            **({"stripped": stripped} if stripped else {}), **(edited or {})})
        return {"ok": True, "name": done.get("name", name), "usage": done.get("usage"), "report": report.json()}

    async def _strip(self, viewer: Any, server: str, name: str, body: bytes, report: Report, strip: frozenset[str],
                     edited: dict[str, Any] | None) -> tuple[bytes, Report, dict[str, Any]]:
        """Takes out what a player without OP may not place and keeps the rest; reported silently."""
        limits = self.module.options.limits
        try:
            cleaned, summary = await asyncio.to_thread(partial(apply, clean_commands=True), body,
                                                       strip_plan(report.ids, strip, COMMAND_ENTITIES), limits)
            checked: Report = await asyncio.to_thread(inspect, cleaned, limits)
        except (EditError, SchemError) as error:     # cannot be cleaned here (very large palettes): refused
            self._alert(viewer, server, "commands", {"file": name, "size": len(body), "danger": report.danger,
                                                     "blocks": sorted(strip), "reason": str(error)})
            raise self._error(403, "文件含有本服不允许放置的内容，只有本服 OP 可以上传") from error
        if checked.danger:
            self._alert(viewer, server, "commands", {"file": name, "size": len(body), "danger": checked.danger})
            raise self._error(403, "文件含有命令（" + "；".join(checked.danger) + "），只有本服 OP 可以上传")
        detail = {"blocks": sorted(strip), "cells": summary.blocks, "entities": summary.entities,
                  "blockEntities": summary.block_entities, "commands": summary.commands}
        self._alert(viewer, server, "stripped", {"file": name, "size": len(body), "danger": report.danger, **detail,
                                                 **({"editedFrom": edited["editedFrom"]} if edited else {})})
        return cleaned, checked, detail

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
        self._check_lock(viewer)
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
