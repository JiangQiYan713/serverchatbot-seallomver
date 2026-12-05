"""Server skin library: the custom skins in each server's SkinsRestorer.

Players list them (one or more servers, on request), save one into their
own copies, or upload one of their copies under a new name. Once a skin is
on a server, its uploader can only ask for it to be deleted; OP / owner
approve (delete) or reject the request, and may delete any skin.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import re
from collections import OrderedDict
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, SKIN_APPLY_TIMEOUT, TRUSTED_SKIN, ApiError
from ..core.records import Session, rank

SKIN_NAME = re.compile(r"[a-z0-9_-]{2,24}")
TEXTURE_HASH = re.compile(r"[0-9a-f]{32,128}")
TEXTURE_CACHE = 512


class ServerSkinRoutes:
    """/api/server-skins…"""

    def _library_session(self, request: web.Request) -> Session:
        session = self._skin_session(request)
        if not self.options.server_skin_library:
            raise ApiError(404, "本站未开放服务器皮肤库")
        return session

    def _skin_servers(self) -> list[dict[str, Any]]:
        return self.data_servers("SkinsRestorer")

    def _skin_server_by_id(self, server_id: str) -> dict[str, Any]:
        server = next((s for s in self._skin_servers() if s["serverId"] == server_id), None)
        if server is None:
            raise ApiError(404, "没有这台服务器，或它没有安装 SkinsRestorer")
        return server

    @staticmethod
    def _skin_name_of(value: Any) -> str:
        name = str(value or "").strip().lower()
        if not SKIN_NAME.fullmatch(name):
            raise ApiError(400, "皮肤名称只能用 2–24 个英文字母、数字、_ 或 -（SkinsRestorer 会转成小写，"
                                "玩家用 /skin <名称> 使用）")
        return name

    async def _server_library(self, server: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            data = await self._request(server["serverId"], "web.skin.library.list", {}, timeout=30)
        except ApiError as error:
            if "未知请求" in error.message:
                raise ApiError(503, f"{server['displayName']} 的插件版本过旧（服务器皮肤库需要 1.4.0+）") from error
            raise
        return [s for s in data.get("skins") or [] if isinstance(s, dict)]

    async def list_server_skins(self, request: web.Request) -> web.StreamResponse:
        """?servers=a,b → the skins on those servers (nothing is asked
        without it: listing touches each server's storage)."""
        session = await self._refresh_role(self._library_session(request))
        servers = self._skin_servers()
        wanted = [s for s in request.query.get("servers", "").split(",") if s]
        chosen = [s for s in servers if s["serverId"] in wanted]
        manager = rank(session.role) >= rank("op")
        skins: list[dict[str, Any]] = []
        errors: list[str] = []

        async def one(server: dict[str, Any]) -> None:
            try:
                listed = await self._server_library(server)
            except ApiError as error:
                errors.append(f"{server['displayName']}：{error.message}")
                return
            rows = self.store.server_skin_rows(server["serverId"])
            self.store.forget_server_skins(server["serverId"], {str(s.get("name")) for s in listed})
            for item in listed:
                url = str(item.get("url", ""))
                row = rows.get(str(item.get("name")), {})
                mine = row.get("uploader") == session.name.casefold()
                skins.append({
                    "server": server["serverId"], "serverName": server["displayName"],
                    "name": item.get("name"), "variant": "slim" if item.get("variant") == "slim" else "classic",
                    "texture": url.rsplit("/", 1)[-1] if TRUSTED_SKIN.fullmatch(url) else "",
                    "uploader": row.get("uploader", ""), "mine": mine,
                    "deleteRequested": bool(row.get("delete_requested")),
                    "deleteReason": row.get("delete_reason", "") if manager or mine else "",
                    "canDelete": manager, "canRequest": mine and not manager,
                })

        await asyncio.gather(*(one(server) for server in chosen))
        skins.sort(key=lambda s: (str(s["name"]), s["serverName"]))
        return web.json_response({
            "servers": [{"id": s["serverId"], "name": s["displayName"]} for s in servers],
            "skins": skins, "errors": errors, "manager": manager,
            "pending": self.store.pending_skin_requests() if manager else 0,
            "writable": True,
        })

    async def server_skin_texture(self, request: web.Request) -> web.StreamResponse:
        """The PNG of a texture (thumbnails and 3D preview of server skins)."""
        self._library_session(request)
        digest = request.match_info["hash"]
        if not TEXTURE_HASH.fullmatch(digest):
            raise ApiError(400, "皮肤无效")
        png = await self._texture_png(digest)
        if png is None:
            raise ApiError(502, "暂时无法下载这个皮肤")
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

    async def _texture_png(self, digest: str) -> bytes | None:
        cache: OrderedDict[str, bytes] = self._texture_cache
        if digest in cache:
            cache.move_to_end(digest)
            return cache[digest]
        folder = self.web_root.parent / "skin-cache"
        path = folder / f"{digest}.png"
        if path.is_file():
            png = path.read_bytes()
        else:
            png = await self._download_png(f"https://textures.minecraft.net/texture/{digest}")
            if png is None:
                return None
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        cache[digest] = png
        while len(cache) > TEXTURE_CACHE:
            cache.popitem(last=False)
        return png

    async def upload_server_skin(self, request: web.Request) -> web.StreamResponse:
        """{copy, server, name}: one of my copies → a new custom skin on that server."""
        session = await self._refresh_role(self._library_session(request))
        data = await self._json(request)
        server = self._skin_server_by_id(str(data.get("server", "")))
        name = self._skin_name_of(data.get("name"))
        try:
            copy_id = int(data.get("copy"))
        except (TypeError, ValueError) as error:
            raise ApiError(400, "请选择一个皮肤副本") from error
        found = self.store.skin_png(session.name, copy_id)
        if found is None:
            raise ApiError(404, "没有这个皮肤副本")
        png, variant = found
        digest = hashlib.sha256(png).hexdigest()
        listed = await self._server_library(server)
        if any(str(item.get("name")) == name for item in listed):
            raise ApiError(409, f"{server['displayName']} 上已经有名为 {name} 的皮肤")
        same = next((row for row in self.store.server_skin_rows(server["serverId"]).values()
                     if row["sha256"] == digest), None)
        if same is not None:
            raise ApiError(409, f"{server['displayName']} 上的皮肤 {same['name']} 与它的内容完全相同")
        result = await self._request(
            server["serverId"], "web.skin.library.add",
            {"name": name, "png": base64.b64encode(png).decode("ascii"), "variant": variant},
            timeout=SKIN_APPLY_TIMEOUT,
        )
        url = str(result.get("url", ""))
        self.store.add_server_skin(server["serverId"], name, session.name, digest,
                                   url if TRUSTED_SKIN.fullmatch(url) else "")
        self.store.audit(session.name, session.role, "skin.library.add", server=server["serverId"],
                         ip=self.client_ip(request), detail={"name": name, "copy": copy_id})
        LOGGER.info("%s 把皮肤副本 %d 上传到 %s 的皮肤库：%s", session.name, copy_id, server["serverId"], name)
        return web.json_response({"ok": True, "name": result.get("name", name)})

    async def save_server_skin(self, request: web.Request) -> web.StreamResponse:
        """{server, name}: a server skin → a new copy in my library."""
        session = self._library_session(request)
        data = await self._json(request)
        server = self._skin_server_by_id(str(data.get("server", "")))
        name = self._skin_name_of(data.get("name"))
        item = next((s for s in await self._server_library(server) if str(s.get("name")) == name), None)
        if item is None:
            raise ApiError(404, f"{server['displayName']} 上没有名为 {name} 的皮肤")
        url = str(item.get("url", ""))
        if not TRUSTED_SKIN.fullmatch(url):
            raise ApiError(502, "这个皮肤的材质地址无效")
        await self._skin_library(session)  # copy one first, as on every first visit
        if len(self.store.skins(session.name)) >= self.options.max_skin_copies:
            raise ApiError(409, f"最多保存 {self.options.max_skin_copies} 个皮肤副本，请先删除一些")
        png = await self._texture_png(url.rsplit("/", 1)[-1])
        if png is None:
            raise ApiError(502, "暂时无法下载这个皮肤")
        digest = hashlib.sha256(png).hexdigest()
        same = next((c for c in self.store.skins(session.name) if c["sha256"] == digest), None)
        if same is not None:
            raise ApiError(409, f"副本“{same['label']}”已经是这个皮肤")
        variant = "slim" if item.get("variant") == "slim" else "classic"
        copy_id = self.store.add_skin(session.name, name, variant, png, texture_url=url)
        return web.json_response({"ok": True, "id": copy_id})

    async def delete_server_skin(self, request: web.Request) -> web.StreamResponse:
        """{server, name, reason?}: OP / owner delete; the uploader asks for deletion."""
        session = await self._refresh_role(self._library_session(request))
        data = await self._json(request)
        server = self._skin_server_by_id(str(data.get("server", "")))
        name = self._skin_name_of(data.get("name"))
        row = self.store.server_skin_rows(server["serverId"]).get(name)
        if rank(session.role) >= rank("op"):
            await self._request(server["serverId"], "web.skin.library.remove", {"name": name}, timeout=30)
            self.store.forget_server_skins(server["serverId"],
                                           set(self.store.server_skin_rows(server["serverId"])) - {name})
            self.store.audit(session.name, session.role, "skin.library.delete", server=server["serverId"],
                             target=(row or {}).get("uploader", ""), ip=self.client_ip(request),
                             detail={"name": name})
            return web.json_response({"ok": True, "deleted": True})
        if row is None or row["uploader"] != session.name.casefold():
            raise ApiError(403, "只能申请删除自己上传的皮肤")
        reason = str(data.get("reason", "")).strip()[:200]
        self.store.request_server_skin_delete(server["serverId"], name, reason)
        self.store.audit(session.name, session.role, "skin.library.request", server=server["serverId"],
                         ip=self.client_ip(request), detail={"name": name, "reason": reason})
        return web.json_response({"ok": True, "requested": True})

    async def reject_server_skin_request(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        if rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 和 owner 可以处理删除申请")
        data = await self._json(request)
        server = self._skin_server_by_id(str(data.get("server", "")))
        name = self._skin_name_of(data.get("name"))
        row = self.store.server_skin_rows(server["serverId"]).get(name)
        self.store.clear_server_skin_request(server["serverId"], name)
        self.store.audit(session.name, session.role, "skin.library.reject", server=server["serverId"],
                         target=(row or {}).get("uploader", ""), ip=self.client_ip(request), detail={"name": name})
        return web.json_response({"ok": True})
