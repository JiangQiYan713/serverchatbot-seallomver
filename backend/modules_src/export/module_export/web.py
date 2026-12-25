"""The website extension: the 数据导出 widget (``export``) and /api/exports… (the URLs module_MCwebsite used)."""
from __future__ import annotations

import asyncio
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from aiohttp import web

from .collect import CONTENTS, FORMATS
from .inspect import InspectError, inspect_package
from .store import ACTIVE

INSPECT_MAX_BYTES = 256 * 1024 * 1024
INSPECT_CHUNK = 256 * 1024
_INSPECTING = asyncio.Semaphore(2)  # unpacking is CPU / disk work: two at a time

PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


class ExportWeb:
    name = "export"
    script = "export.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "export", "title": "数据导出", "tier": "player", "description": "打包下载自己的游戏数据（加密 zip）",
         "min_w": 2, "min_h": 2, "w": 4, "h": 4,
         "dependencies": {"modules": ["MCwebsite", "export", "MCserver"], "plugins": ["MatrixChatBridge"]}},
    ]

    def __init__(self, module: Any):
        self.module = module
        self.routes = [
            ("GET", r"/api/exports", self.list),
            ("POST", r"/api/exports", self.create),
            ("POST", r"/api/exports/inspect", self.inspect),
            ("GET", r"/api/exports/(?P<id>[^/]+)/download", self.download),
            ("DELETE", r"/api/exports/(?P<id>[^/]+)", self.delete),
        ]

    @property
    def website(self) -> Any:
        return self.module.website()

    @property
    def store(self) -> Any:
        return self.module.store

    def _error(self, status: int, message: str) -> Exception:
        return self.website.Error(status, message)

    def _enabled(self) -> None:
        if not self.module.options.enabled:
            raise self._error(404, "本站未开放数据导出")

    def visible(self, widget_id: str, role: str) -> bool:
        return self.module.options.enabled

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        raise self._error(404, "不支持")

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        self._enabled()
        return self._overview(viewer.name)

    def _job_view(self, job: dict[str, Any]) -> dict[str, Any]:
        view = {key: job[key] for key in ("id", "status", "progress", "step", "size", "password_mode",
                                          "contents", "formats", "error")}
        for key in ("created", "started", "finished", "expires"):
            view[key] = int(job[key] * 1000) if job.get(key) else None
        view["position"] = self.module.queue.position(job["id"]) if job["status"] == "queued" else 0
        return view

    def _cooldown_left(self, name: str) -> int:
        last = self.store.last_finished_export(name)
        if last is None:
            return 0
        return max(0, int(last + self.module.options.cooldown_seconds - time.time()))

    def _overview(self, name: str) -> dict[str, Any]:
        jobs = [self._job_view(job) for job in self.store.export_jobs(name)]
        options = self.module.options
        return {
            "jobs": jobs,
            "active": any(job["status"] in ACTIVE for job in jobs),
            "cooldownSeconds": self._cooldown_left(name),
            "contents": CONTENTS, "formats": FORMATS,
            "passwordModes": {"authme": "用我的 AuthMe（游戏）密码加密",
                              "generated": "由网站生成一个密码（只显示一次）"},
            "authmeAvailable": self.website.password_login_possible()[0],
            "keepHours": options.keep_seconds // 3600,
            "cooldownMinutes": options.cooldown_seconds // 60,
        }

    async def list(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        self._enabled()
        return self._overview(viewer.name)

    async def create(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        self._enabled()
        data = await call.json()
        contents = [c for c in data.get("contents") or [] if c in CONTENTS]
        formats = [f for f in data.get("formats") or [] if f in FORMATS]
        if not contents:
            raise self._error(400, "请至少选择一项要导出的内容")
        if any(job["status"] in ACTIVE for job in self.store.export_jobs(viewer.name)):
            raise self._error(409, "你已经有一个导出任务正在进行，请等它完成")
        left = self._cooldown_left(viewer.name)
        if left:
            raise self._error(429, f"导出冷却中，请 {left // 60} 分 {left % 60} 秒后再试")
        mode = data.get("passwordMode")
        if mode == "authme":
            password = data.get("password")
            if not isinstance(password, str) or not password:
                raise self._error(400, "请输入你的 AuthMe 密码")
            await self.website.check_game_password(viewer, password)
            shown = None
        elif mode == "generated":
            password = shown = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(16))
        else:
            raise self._error(400, "请选择加密密码的方式")
        job_id = secrets.token_urlsafe(12)
        self.store.create_export(job_id, viewer.name, mode, contents, formats or ["json"])
        self.module.queue.submit(job_id, password)
        self.website.audit(viewer, "export.create", target=viewer.name,
                           detail={"job": job_id, "contents": contents, "formats": formats, "passwordMode": mode})
        return {"ok": True, "job": self._job_view(self.store.export_job(job_id)), "password": shown}

    def _own_job(self, viewer: Any, call: Any) -> dict[str, Any]:
        job = self.store.export_job(call.match["id"])
        if job is None or job["name_key"] != viewer.name.casefold():
            raise self._error(404, "没有这个数据包")
        return job

    async def download(self, request: web.Request, call: Any) -> web.StreamResponse:
        viewer = await call.viewer(player=True)
        job = self._own_job(viewer, call)
        folder = self.module.queue.folder
        path = folder / job["file"] if job["file"] else None
        if job["status"] != "done" or path is None or not path.is_file():
            raise self._error(410, "数据包已过期或还没有完成")
        self.website.audit(viewer, "export.download", target=viewer.name, detail={"job": job["id"]})
        name = f"{viewer.name}-游戏数据-{time.strftime('%Y%m%d-%H%M', time.localtime(job['finished']))}.zip"
        return web.FileResponse(path, headers={
            "Content-Disposition": f"attachment; filename=\"export.zip\"; filename*=UTF-8''{quote(name)}",
            "Content-Type": "application/zip", "Cache-Control": "private, no-store",
        })

    async def delete(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        job = self._own_job(viewer, call)
        if job["status"] in ACTIVE:
            raise self._error(409, "任务还在进行中")
        if job["file"]:
            (self.module.queue.folder / job["file"]).unlink(missing_ok=True)
        # Keep the row (status expired) so the cooldown still counts.
        self.store.update_export(job["id"], status="expired" if job["status"] == "done" else job["status"], file="")
        self.website.audit(viewer, "export.delete", target=viewer.name, detail={"job": job["id"]})
        return {"ok": True}

    async def inspect(self, request: web.Request, call: Any) -> web.StreamResponse:
        """multipart {file, password}: a data package → its files, decoded
        for the page's tree view. The upload is deleted right away."""
        self._enabled()
        await call.viewer(player=True)
        folder = self.module.queue.folder / "inspect"
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / f"{secrets.token_hex(12)}.zip"
        password = ""
        size = 0
        try:
            reader = await request.multipart()
            async for part in reader:
                if part.name == "password":
                    password = (await part.text())[:256]
                elif part.name == "file" and size == 0:
                    with temporary.open("wb") as output:
                        while chunk := await part.read_chunk(INSPECT_CHUNK):
                            size += len(chunk)
                            if size > INSPECT_MAX_BYTES:
                                raise self._error(413, f"数据包不能超过 {INSPECT_MAX_BYTES // 1024 // 1024} MB")
                            output.write(chunk)
            if size == 0:
                raise self._error(400, "请选择数据包（.zip）")
            if _INSPECTING.locked():
                raise self._error(429, "正在解析其他数据包，请稍后再试")
            async with _INSPECTING:
                try:
                    result = await asyncio.to_thread(inspect_package, temporary, password)
                except InspectError as error:
                    raise self._error(400, str(error)) from error
        finally:
            temporary.unlink(missing_ok=True)
        return web.json_response(result, headers={"Cache-Control": "no-store"})
