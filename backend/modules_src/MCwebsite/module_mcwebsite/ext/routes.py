"""/api/ext/<name>/… and /ext/<name>/…: what extensions (other modules) add to the website."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import rank
from ..widgets.catalog import Widget, allowed
from .registry import File, PublicFile, RouteCall, Viewer


# Features that moved out of module_MCwebsite in 2.12.0-beta.1: their URLs → the module that answers them now
MOVED = {"/api/perf": "perf", "/api/exports": "export", "/api/birthday": "birthday", "/api/admin/birthday": "birthday",
         "/api/plugins": "plugins", "/api/links": "LANlink", "/lan/": "LANlink"}


class ExtensionRoutes:
    """Extension widgets, API calls and static files."""

    def _viewer(self, session: Any, request: web.Request) -> Viewer:
        from ..auth.access import MANAGEMENT_AREAS
        manage = frozenset(a for a in MANAGEMENT_AREAS if self.can_manage(session, a))
        hosts = frozenset(o.split("://", 1)[-1].rsplit(":", 1)[0].strip("[]").lower()
                          for o in self._allowed_origins(request))
        return Viewer(session.name, session.role, bool(session.guest), self.client_ip(request),
                      frozenset(session.ops), manage, hosts, key_source=lambda: self._map_key(session))

    async def extension_route(self, request: web.Request) -> web.StreamResponse:
        """2.12.0-beta.1: /api/… and /lan/… paths no built-in route answers → an extension's ``routes``."""
        import re
        for extension in self.website_api.extensions():
            for method, pattern, handler in getattr(extension, "routes", None) or ():
                if method not in ("*", request.method) and not (method == "GET" and request.method == "HEAD"):
                    continue
                match = re.fullmatch(pattern, request.path)
                if match is None:
                    continue
                result = await handler(request, RouteCall(self, request, match))
                return result if isinstance(result, web.StreamResponse) else web.json_response(result)
        for prefix, module in MOVED.items():
            if request.path.startswith(prefix):
                raise ApiError(404, f"这个功能在 module_{module} 里，它没有安装或没有启用（module install {module}）")
        raise ApiError(404, "没有这个接口")

    def is_birthday(self, name: str) -> bool:
        """Today is the player's birthday (module_birthday; False without it), for the page effect."""
        extension = self.website_api.extension("birthday")
        try:
            return bool(extension.is_birthday(name)) if extension is not None else False
        except Exception:   # noqa: BLE001 - optional
            return False

    def _extension_area(self, widget_id: str) -> str:
        """``area`` of an extension widget: only those who may manage it see it."""
        owner = self.website_api.widget_owner(widget_id)
        return str(owner[1].get("area", "")) if owner else ""

    def extension_widgets(self, session) -> list[Widget]:
        """Widgets of registered extensions this session (or role) may see."""
        role = session if isinstance(session, str) else session.role
        result = []
        for extension in self.website_api.extensions():
            visible = getattr(extension, "visible", None)
            for raw in extension.widgets:
                widget = Widget(str(raw["id"]), str(raw.get("title", raw["id"])), str(raw["tier"]),
                                description=str(raw.get("description", "")),
                                extras=tuple(str(x) for x in raw.get("extras") or () if x in ("op", "owner")),
                                min_w=int(raw.get("min_w", 3)), min_h=int(raw.get("min_h", 2)),
                                w=int(raw.get("w", 4)), h=int(raw.get("h", 3)),
                                split_from=str(raw.get("split_from", "")))
                if not allowed(widget, role):
                    continue
                if callable(visible) and not visible(widget.id, role):
                    continue
                result.append(widget)
        return result

    async def extension_widget(self, session: Any, request: web.Request, widget_id: str) -> dict[str, Any]:
        owner = self.website_api.widget_owner(widget_id)
        if owner is None or widget_id not in {w.id for w in self.visible_widgets(session)}:
            raise ApiError(404, "没有这个组件")
        return await owner[0].widget(widget_id, self._viewer(session, request))

    async def extension_api(self, request: web.Request) -> web.StreamResponse:
        extension = self.website_api.extension(request.match_info["name"])
        if extension is None:
            raise ApiError(404, "这个功能的模块没有加载")
        session = await self._refresh_role(self._require(request))
        data: dict[str, Any] = {}
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.can_read_body:
            if request.content_type in ("application/json", ""):
                data = await self._json(request)
            else:   # a file upload, streamed (not limited by the JSON body size)
                limit = int(getattr(extension, "upload_max_bytes", 0) or 0)
                if not limit:
                    raise ApiError(415, "请求格式错误")
                if getattr(extension, "upload_dir", None) is not None:      # 2.11.0-beta.12: to disk
                    return await self._extension_upload_to_file(request, extension, session, limit)
                body = bytearray()
                async for chunk in request.content.iter_chunked(65536):
                    body += chunk
                    if len(body) > limit:
                        raise ApiError(413, f"文件不能超过 {max(1, limit // 1024 // 1024)} MB")
                from urllib.parse import unquote
                data = {"_body": bytes(body), "_type": request.content_type,
                        "_name": unquote(request.headers.get("X-File-Name", ""))[:200]}
        result = await extension.handle(request.method, request.match_info["path"], self._viewer(session, request),
                                        data, dict(request.query))
        if isinstance(result, File):
            from urllib.parse import quote
            headers = {"Cache-Control": f"private, max-age={result.cache_seconds}" if result.cache_seconds else "no-store"}
            if result.filename:
                headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(result.filename)}"
            else:
                headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
            return web.Response(body=result.body, content_type=result.content_type, headers=headers)
        return web.json_response(result)

    async def _extension_upload_to_file(self, request: web.Request, extension: Any, session: Any,
                                        limit: int) -> web.StreamResponse:
        import secrets
        from urllib.parse import unquote
        folder = Path(extension.upload_dir)
        folder.mkdir(parents=True, exist_ok=True)
        temp = folder / f".upload-{secrets.token_hex(8)}.part"
        size = 0
        try:
            with temp.open("wb") as out:
                async for chunk in request.content.iter_chunked(1 << 20):
                    size += len(chunk)
                    if size > limit:
                        raise ApiError(413, f"文件不能超过 {max(1, limit // 1024 // 1024)} MB")
                    out.write(chunk)
            data = {"_path": temp, "_size": size, "_type": request.content_type,
                    "_name": unquote(request.headers.get("X-File-Name", ""))[:200]}
            result = await extension.handle(request.method, request.match_info["path"], self._viewer(session, request),
                                            data, dict(request.query))
        finally:
            temp.unlink(missing_ok=True)
        return web.json_response(result)

    async def public_file(self, request: web.Request) -> web.StreamResponse:
        """2.11.0-beta.12: /pub/<name>/<path>, no login (an extension's public files, e.g. resource packs)."""
        extension = self.website_api.extension(request.match_info["name"])
        handler = getattr(extension, "public", None) if extension is not None else None
        if handler is None:
            raise web.HTTPNotFound()
        result = await handler(request.match_info["path"], self.client_ip(request))
        if not isinstance(result, PublicFile) or not Path(result.path).is_file():
            raise web.HTTPNotFound()
        from urllib.parse import quote
        headers = {"Cache-Control": f"public, max-age={result.cache_seconds}, immutable" if result.cache_seconds
                   else "no-cache", "Content-Type": result.content_type}
        if result.filename:
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(result.filename)}"
        return web.FileResponse(result.path, headers=headers)

    async def extension_file(self, request: web.Request) -> web.StreamResponse:
        extension = self.website_api.extension(request.match_info["name"])
        if extension is None:
            raise web.HTTPNotFound()
        root = extension.static_dir.resolve()
        path = (root / request.match_info["path"]).resolve()
        if root not in path.parents or any(part.startswith(".") for part in path.relative_to(root).parts) \
                or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    async def extension_account_rows(self, session: Any, request: web.Request) -> list[dict[str, str]]:
        viewer = self._viewer(session, request)

        async def one(extension: Any) -> list[dict[str, str]]:
            method = getattr(extension, "account_rows", None)
            if method is None:
                return []
            try:
                return [{"label": str(label), "value": str(value)} for label, value in await method(viewer)]
            except Exception:  # an extension must not break the account widget
                LOGGER.exception("扩展 %s 的账号信息读取失败", extension.name)
                return []

        rows = await asyncio.gather(*(one(e) for e in self.website_api.extensions()))
        return [row for group in rows for row in group]

    def widget_info(self, widget: Widget, role: str) -> dict[str, Any]:
        from ..widgets.catalog import dependencies

        info: dict[str, Any] = {"id": widget.id, "title": widget.title, "tier": widget.tier, "extras": list(widget.extras),
                                "description": widget.description, "minW": widget.min_w, "minH": widget.min_h,
                                "w": widget.w, "h": widget.h}
        owner = self.website_api.widget_owner(widget.id)
        if owner is not None:
            info["script"] = f"/ext/{owner[0].name}/{owner[0].script}"
        if rank(role) >= rank("op"):
            info["dependencies"] = dependencies(widget.id, owner[1].get("dependencies") if owner else None)
        return info
