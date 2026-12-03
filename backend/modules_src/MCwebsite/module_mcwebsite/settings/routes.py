"""/api/settings and /api/css (synced per account)."""
from __future__ import annotations

from aiohttp import web

from ..core.http import (
    ApiError,
)
from ..widgets.catalog import available, merge_saved, normalise_settings


class SettingsRoutes:
    """/api/settings and /api/css (synced per account)."""

    async def save_settings(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        data = await self._json(request)
        visible = available(session.role, self._integrations(), self.options.dynmap_url)
        cleaned = normalise_settings(data, visible)
        self.store.save_settings(session.name, merge_saved(self.store.settings(session.name), cleaned))
        return web.json_response({"ok": True, "settings": cleaned})

    async def get_css(self, request: web.Request) -> web.StreamResponse:
        session = self._session(request)
        css = self.store.css(session.name) if session and not session.guest and self.options.allow_css else ""
        return web.Response(text=css, content_type="text/css", headers={"Cache-Control": "no-store"})

    async def put_css(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        if not self.options.allow_css:
            raise ApiError(403, "本站未开放自定义 CSS")
        body = await request.read()
        if len(body) > self.options.max_css_bytes:
            raise ApiError(413, f"CSS 不能超过 {self.options.max_css_bytes // 1024} KB")
        try:
            css = body.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ApiError(400, "CSS 必须是 UTF-8 文本") from error
        # The stylesheet is served as text/css under a strict CSP; this only
        # stops it from closing a <style> element if someone ever inlines it.
        if "</" in css.replace("<\\/", ""):
            raise ApiError(400, "CSS 中不能包含 </")
        self.store.save_css(session.name, css)
        return web.json_response({"ok": True})

    async def delete_css(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self.store.save_css(session.name, "")
        return web.json_response({"ok": True})
