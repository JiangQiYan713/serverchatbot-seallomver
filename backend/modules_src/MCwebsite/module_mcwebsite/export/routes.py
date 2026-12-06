"""/api/exports: request, follow, download and delete one's own data packages."""
from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any
from urllib.parse import quote

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session
from .collect import CONTENTS, FORMATS
from .inspect import InspectError, inspect_package
from .store import ACTIVE

INSPECT_MAX_BYTES = 256 * 1024 * 1024
INSPECT_CHUNK = 256 * 1024
_INSPECTING = asyncio.Semaphore(2)  # unpacking is CPU / disk work: two at a time

PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


class ExportRoutes:
    """Data export jobs."""

    def _export_enabled(self) -> None:
        if not self.options.export_enabled:
            raise ApiError(404, "本站未开放数据导出")

    def _job_view(self, job: dict[str, Any]) -> dict[str, Any]:
        view = {key: job[key] for key in ("id", "status", "progress", "step", "size", "password_mode",
                                          "contents", "formats", "error")}
        for key in ("created", "started", "finished", "expires"):
            view[key] = int(job[key] * 1000) if job.get(key) else None
        view["position"] = self.exports.position(job["id"]) if job["status"] == "queued" else 0
        return view

    def _cooldown_left(self, name: str) -> int:
        last = self.store.last_finished_export(name)
        if last is None:
            return 0
        return max(0, int(last + self.options.export_cooldown_seconds - time.time()))

    def _export_overview(self, session: Session) -> dict[str, Any]:
        jobs = [self._job_view(job) for job in self.store.export_jobs(session.name)]
        return {
            "jobs": jobs,
            "active": any(job["status"] in ACTIVE for job in jobs),
            "cooldownSeconds": self._cooldown_left(session.name),
            "contents": CONTENTS, "formats": FORMATS,
            "passwordModes": {"authme": "用我的 AuthMe（游戏）密码加密",
                              "generated": "由网站生成一个密码（只显示一次）"},
            "authmeAvailable": self.login_state()[0],
            "keepHours": self.options.export_keep_seconds // 3600,
            "cooldownMinutes": self.options.export_cooldown_seconds // 60,
        }

    async def list_exports(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self._export_enabled()
        return web.json_response(self._export_overview(session))

    async def create_export(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self._export_enabled()
        data = await self._json(request)
        contents = [c for c in data.get("contents") or [] if c in CONTENTS]
        formats = [f for f in data.get("formats") or [] if f in FORMATS]
        if not contents:
            raise ApiError(400, "请至少选择一项要导出的内容")
        if any(job["status"] in ACTIVE for job in self.store.export_jobs(session.name)):
            raise ApiError(409, "你已经有一个导出任务正在进行，请等它完成")
        left = self._cooldown_left(session.name)
        if left:
            raise ApiError(429, f"导出冷却中，请 {left // 60} 分 {left % 60} 秒后再试")
        mode = data.get("passwordMode")
        ip = self.client_ip(request)
        if mode == "authme":
            password = data.get("password")
            if not isinstance(password, str) or not password:
                raise ApiError(400, "请输入你的 AuthMe 密码")
            possible, reason = self.login_state()
            if not possible:
                raise ApiError(503, reason)
            since = time.time() - self.options.failure_window_seconds
            if self.store.failures(account=session.name, since=since) >= self.options.max_failures_account:
                raise ApiError(429, "失败次数过多，请稍后再试")
            result = await self._request(self.auth_server()["serverId"], "web.auth",
                                         {"player": session.name, "password": password})
            if not result.get("valid"):
                self.store.record_login(ip, session.name, False)
                raise ApiError(401, "AuthMe 密码错误")
            shown = None
        elif mode == "generated":
            password = shown = "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(16))
        else:
            raise ApiError(400, "请选择加密密码的方式")
        job_id = secrets.token_urlsafe(12)
        self.store.create_export(job_id, session.name, mode, contents, formats or ["json"])
        self.exports.submit(job_id, password)
        self.store.audit(session.name, session.role, "export.create", target=session.name, ip=ip,
                         detail={"job": job_id, "contents": contents, "formats": formats, "passwordMode": mode})
        return web.json_response({"ok": True, "job": self._job_view(self.store.export_job(job_id)),
                                  "password": shown})

    def _own_job(self, session: Session, request: web.Request) -> dict[str, Any]:
        job = self.store.export_job(request.match_info["id"])
        if job is None or job["name_key"] != session.name.casefold():
            raise ApiError(404, "没有这个数据包")
        return job

    async def download_export(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        job = self._own_job(session, request)
        path = self.exports.folder / job["file"] if job["file"] else None
        if job["status"] != "done" or path is None or not path.is_file():
            raise ApiError(410, "数据包已过期或还没有完成")
        self.store.audit(session.name, session.role, "export.download", target=session.name,
                         ip=self.client_ip(request), detail={"job": job["id"]})
        name = f"{session.name}-游戏数据-{time.strftime('%Y%m%d-%H%M', time.localtime(job['finished']))}.zip"
        return web.FileResponse(path, headers={
            "Content-Disposition": f"attachment; filename=\"export.zip\"; filename*=UTF-8''{quote(name)}",
            "Content-Type": "application/zip", "Cache-Control": "private, no-store",
        })

    async def delete_export(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        job = self._own_job(session, request)
        if job["status"] in ACTIVE:
            raise ApiError(409, "任务还在进行中")
        if job["file"]:
            (self.exports.folder / job["file"]).unlink(missing_ok=True)
        # Keep the row (status expired) so the cooldown still counts.
        self.store.update_export(job["id"], status="expired" if job["status"] == "done" else job["status"], file="")
        self.store.audit(session.name, session.role, "export.delete", target=session.name,
                         ip=self.client_ip(request), detail={"job": job["id"]})
        return web.json_response({"ok": True})

    async def inspect_export(self, request: web.Request) -> web.StreamResponse:
        """multipart {file, password}: a data package → its files, decoded
        for the page's tree view. The upload is deleted right away."""
        self._export_enabled()
        self._require(request, player=True)
        folder = self.exports.folder / "inspect"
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
                                raise ApiError(413, f"数据包不能超过 {INSPECT_MAX_BYTES // 1024 // 1024} MB")
                            output.write(chunk)
            if size == 0:
                raise ApiError(400, "请选择数据包（.zip）")
            if _INSPECTING.locked():
                raise ApiError(429, "正在解析其他数据包，请稍后再试")
            async with _INSPECTING:
                try:
                    result = await asyncio.to_thread(inspect_package, temporary, password)
                except InspectError as error:
                    raise ApiError(400, str(error)) from error
        finally:
            temporary.unlink(missing_ok=True)
        return web.json_response(result, headers={"Cache-Control": "no-store"})
