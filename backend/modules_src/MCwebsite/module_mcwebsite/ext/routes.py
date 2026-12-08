"""/api/ext/<name>/… and /ext/<name>/…: what extensions (other modules) add to the website."""
from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import rank
from ..widgets.catalog import Widget, allowed
from .registry import Viewer


class ExtensionRoutes:
    """Extension widgets, API calls and static files."""

    def _viewer(self, session: Any, request: web.Request) -> Viewer:
        return Viewer(session.name, session.role, bool(session.guest), self.client_ip(request))

    def extension_widgets(self, role: str) -> list[Widget]:
        """Widgets of registered extensions this role may see."""
        result = []
        for extension in self.website_api.extensions():
            visible = getattr(extension, "visible", None)
            for raw in extension.widgets:
                widget = Widget(str(raw["id"]), str(raw.get("title", raw["id"])), str(raw["tier"]),
                                description=str(raw.get("description", "")),
                                min_w=int(raw.get("min_w", 3)), min_h=int(raw.get("min_h", 2)),
                                w=int(raw.get("w", 4)), h=int(raw.get("h", 3)))
                if not allowed(widget, role):
                    continue
                if callable(visible) and not visible(widget.id, role):
                    continue
                result.append(widget)
        return result

    async def extension_widget(self, session: Any, request: web.Request, widget_id: str) -> dict[str, Any]:
        owner = self.website_api.widget_owner(widget_id)
        if owner is None or widget_id not in {w.id for w in self.visible_widgets(session.role)}:
            raise ApiError(404, "没有这个组件")
        return await owner[0].widget(widget_id, self._viewer(session, request))

    async def extension_api(self, request: web.Request) -> web.StreamResponse:
        extension = self.website_api.extension(request.match_info["name"])
        if extension is None:
            raise ApiError(404, "这个功能的模块没有加载")
        session = await self._refresh_role(self._require(request))
        data: dict[str, Any] = {}
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.can_read_body:
            data = await self._json(request)
        result = await extension.handle(request.method, request.match_info["path"], self._viewer(session, request),
                                        data, dict(request.query))
        return web.json_response(result)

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

        info: dict[str, Any] = {"id": widget.id, "title": widget.title, "tier": widget.tier,
                                "description": widget.description, "minW": widget.min_w, "minH": widget.min_h,
                                "w": widget.w, "h": widget.h}
        owner = self.website_api.widget_owner(widget.id)
        if owner is not None:
            info["script"] = f"/ext/{owner[0].name}/{owner[0].script}"
        if rank(role) >= rank("op"):
            info["dependencies"] = dependencies(widget.id, owner[1].get("dependencies") if owner else None)
        return info
