"""Skin library through SkinsRestorer: /api/skins…, /api/skin.png."""
from __future__ import annotations

import base64
import io
from datetime import datetime
from typing import Any

from aiohttp import web

from app.network import read_limited

from ..core.http import (
    LOGGER,
    MAX_SKIN_BYTES,
    SKIN_APPLY_TIMEOUT,
    TRUSTED_SKIN,
    ApiError,
)
from ..core.records import VARIANTS, Session


class SkinRoutes:
    """Skin library through SkinsRestorer: /api/skins…, /api/skin.png."""

    def _skin_server(self) -> dict[str, Any]:
        """skins.server_id, else the authentication server, else any data
        server with SkinsRestorer (on a BungeeCord network SkinsRestorer
        usually runs on every backend server in proxy mode)."""
        return self.server_for(None, "SkinsRestorer", preferred=self.options.skin_server_id)

    def _skin_session(self, request: web.Request) -> Session:
        session = self._require(request, player=True)
        if not self._integrations().get("SkinsRestorer"):
            raise ApiError(404, "服务器没有安装 SkinsRestorer，皮肤功能不可用")
        return session

    async def _skin_name(self, session: Session) -> str:
        """The skin name PlaceholderAPI reports (skins.name_placeholder, e.g.
        %skinsrestorer_skin_name% or a ParseOther placeholder); '' when the
        placeholder is not answered."""
        template = self.options.skin_name_placeholder
        if not template:
            return ""
        try:
            info = await self._request(self._skin_server()["serverId"], "web.player",
                                       {"player": session.name, "placeholders": {"skin": template}})
        except ApiError:
            return ""
        value = str((info.get("placeholders") or {}).get("skin", "")).strip()
        return "" if not value or value == template or "%" in value else value[:64]

    async def _skin_library(self, session: Session) -> dict[str, Any]:
        """The copies; the first visit stores the skin SkinsRestorer currently
        gives the player as copy number one."""
        notice = ""
        skin_name = await self._skin_name(session)
        if not self.store.skin_library_initialized(session.name):
            server = self._skin_server()
            current = await self._request(
                server["serverId"], "web.skin.current", {"player": session.name}, timeout=30
            )
            if current.get("found"):
                url = str(current.get("url", ""))
                png = await self._download_png(url) if TRUSTED_SKIN.fullmatch(url) else None
                if png is None:
                    raise ApiError(502, "暂时无法下载你当前的皮肤，请稍后再试")
                variant = "slim" if current.get("variant") == "slim" else "classic"
                label = self._label(skin_name, "当前皮肤")
                self.store.add_skin(session.name, label, variant, png, active=True, texture_url=url)
            else:
                notice = "SkinsRestorer 没有为你设置皮肤（游戏里显示默认皮肤），可以上传一个。"
            self.store.mark_skin_library(session.name)
        copies = self.store.skins(session.name)
        return {
            "skinName": skin_name,
            "copies": [
                {"id": c["id"], "label": c["label"], "variant": c["variant"], "active": c["active"],
                 "created": int(c["created"] * 1000), "inGame": bool(c["texture_url"]),
                 "signed": bool(c["texture_value"]), "servers": [x for x in c["servers"].split(",") if x]}
                for c in copies
            ],
            "max": self.options.max_skin_copies,
            "notice": notice,
        }

    async def list_skins(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        return web.json_response(await self._skin_library(session))

    @staticmethod
    def _clean_png(data: bytes) -> bytes:
        """Re-encodes an uploaded skin (drops any extra PNG chunks)."""
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "PNG":
                    raise ApiError(400, "皮肤必须是 PNG 图片")
                if image.size not in {(64, 64), (64, 32)}:
                    raise ApiError(400, "皮肤尺寸必须是 64×64（或旧版 64×32）")
                clean = image.convert("RGBA")
        except ApiError:
            raise
        except Exception as error:
            raise ApiError(400, "无法读取这张图片") from error
        buffer = io.BytesIO()
        clean.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()

    @staticmethod
    def _label(value: Any, default: str) -> str:
        text = " ".join(str(value or "").split())[:32]
        return text or default

    async def upload_skin(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        await self._skin_library(session)  # make sure copy one exists first
        if len(self.store.skins(session.name)) >= self.options.max_skin_copies:
            raise ApiError(409, f"最多保存 {self.options.max_skin_copies} 个皮肤副本，请先删除一些")
        body = await request.read()
        if not body or len(body) > MAX_SKIN_BYTES:
            raise ApiError(413, f"皮肤文件不能超过 {MAX_SKIN_BYTES // 1024} KB")
        png = self._clean_png(body)
        variant = request.query.get("variant", "classic")
        if variant not in VARIANTS:
            raise ApiError(400, "模型只能是 classic 或 slim")
        label = self._label(request.query.get("label"), f"皮肤 {datetime.now():%m-%d %H:%M}")
        skin_id = self.store.add_skin(session.name, label, variant, png)
        return web.json_response({"ok": True, "id": skin_id})

    def _skin_id(self, request: web.Request) -> int:
        return int(request.match_info["id"])

    async def skin_file(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        found = self.store.skin_png(session.name, self._skin_id(request))
        if found is None:
            raise ApiError(404, "没有这个皮肤副本")
        return web.Response(body=found[0], content_type="image/png",
                            headers={"Cache-Control": "private, max-age=86400"})

    async def edit_skin(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        data = await self._json(request)
        variant = data.get("variant")
        if variant is not None and variant not in VARIANTS:
            raise ApiError(400, "模型只能是 classic 或 slim")
        label = self._label(data["label"], "未命名") if "label" in data else None
        if not self.store.update_skin(session.name, self._skin_id(request), label=label, variant=variant):
            raise ApiError(404, "没有这个皮肤副本")
        return web.json_response({"ok": True})

    async def remove_skin(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        skin_id = self._skin_id(request)
        current = next((c for c in self.store.skins(session.name) if c["id"] == skin_id), None)
        if current is None:
            raise ApiError(404, "没有这个皮肤副本")
        if current["active"]:
            raise ApiError(409, "不能删除正在使用的皮肤，请先启用另一个")
        self.store.delete_skin(session.name, skin_id)
        return web.json_response({"ok": True})

    async def activate_skin(self, request: web.Request) -> web.StreamResponse:
        """Makes a copy the player's skin in game on the chosen servers
        ({servers: [ids]} or "all"; default: the skin server). The first
        server has MineSkin sign the PNG unless the copy already carries a
        texture Mojang signed; the others reuse that signature."""
        session = self._skin_session(request)
        skin_id = self._skin_id(request)
        found = self.store.skin_png(session.name, skin_id)
        if found is None:
            raise ApiError(404, "没有这个皮肤副本")
        png, variant = found
        data = await self._json(request) if request.can_read_body else {}
        available = self.data_servers("SkinsRestorer")
        wanted = data.get("servers")
        if wanted == "all":
            targets = available
        elif isinstance(wanted, list) and wanted:
            targets = [s for s in available if s["serverId"] in {str(w) for w in wanted}]
            if not targets:
                raise ApiError(404, "所选服务器没有连接，或没有安装 SkinsRestorer")
        else:
            targets = [self._skin_server()]
        value, signature = self.store.skin_texture(session.name, skin_id)
        results, applied, url, applied_now = [], [], "", False
        for server in targets:
            payload = {"player": session.name, "png": base64.b64encode(png).decode("ascii"), "variant": variant}
            if value and signature:
                payload.update(value=value, signature=signature)
            try:
                result = await self._request(server["serverId"], "web.skin.apply", payload, timeout=SKIN_APPLY_TIMEOUT)
            except ApiError as error:
                results.append({"server": server["serverId"], "name": server["displayName"], "ok": False,
                                "error": error.message})
                continue
            value = str(result.get("value", "") or value)
            signature = str(result.get("signature", "") or signature)
            url = str(result.get("url", "")) or url
            applied_now = applied_now or bool(result.get("appliedNow"))
            applied.append(server["serverId"])
            results.append({"server": server["serverId"], "name": server["displayName"], "ok": True,
                            "appliedNow": bool(result.get("appliedNow"))})
        if not applied:
            raise ApiError(502, "；".join(f"{r['name']}：{r['error']}" for r in results) or "没有可用的服务器")
        self.store.activate_skin(session.name, skin_id, url if TRUSTED_SKIN.fullmatch(url) else "")
        self.store.record_applied(session.name, skin_id, applied, value, signature)
        LOGGER.info("%s 通过网页更换了皮肤（副本 %d，服务器 %s）", session.name, skin_id, "、".join(applied))
        return web.json_response({"ok": True, "appliedNow": applied_now, "results": results})

    async def skin(self, request: web.Request) -> web.StreamResponse:
        session = self._skin_session(request)
        await self._skin_library(session)
        active = self.store.active_skin(session.name)
        if active is None:
            raise ApiError(404, "没有正在使用的皮肤")
        return web.Response(body=active[1], content_type="image/png",
                            headers={"Cache-Control": "private, no-cache"})

    async def _download_png(self, url: str) -> bytes | None:
        async def fetch(session: Any) -> bytes | None:
            async with session.get(url) as response:
                if response.status != 200:
                    return None
                return await read_limited(response, 65_536)

        try:
            data = await self.http.request(fetch)
        except Exception as error:
            LOGGER.info("下载皮肤 %s 失败：%s", url, error)
            return None
        if data is None:
            return None
        try:
            return self._clean_png(data)
        except ApiError:
            return None
