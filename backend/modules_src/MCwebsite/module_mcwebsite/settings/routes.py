"""/api/settings: theme, 3D viewer and page layout (synced per account)."""
from __future__ import annotations

from aiohttp import web

from ..core.http import ApiError
from ..widgets.catalog import merge_saved, normalise_settings


class SettingsRoutes:
    """/api/settings (the custom CSS routes are in css/)."""

    # widgets for website-wide management: shown to whoever may manage that area
    WIDGET_AREAS = {"audit": "audit", "birthdays": "birthdays"}

    def visible_widgets(self, session) -> list:
        """Widgets this session may see: by role, plus per-area management
        (management.*) and, for 管理员 (AuthMe passwords), OP of the login server."""
        from ..widgets.catalog import available

        role = session if isinstance(session, str) else session.role
        widgets = available(role, self._integrations(), self.map_available(),
                            css=self.options.allow_css, leaderboard=self.leaderboard_tier(),
                            birthday=self.options.birthdays_enabled) + self.extension_widgets(session)
        if isinstance(session, str):
            return widgets
        auth = self.auth_server()
        result = []
        for widget in widgets:
            area = self.WIDGET_AREAS.get(widget.id) or self._extension_area(widget.id)
            if area and not self.can_manage(session, area):
                continue
            if widget.id == "admin" and not (auth is not None and session.owner):   # owner widget (2.5.0)
                continue
            result.append(widget)
        return result

    async def save_pref(self, request: web.Request) -> web.StreamResponse:
        """PUT {"key", "value"}: one remembered choice of a widget (value null forgets it)."""
        from ..widgets.catalog import PREF_KEY, normalise_prefs

        session = self._require(request, player=True)
        data = await self._json(request)
        key = data.get("key")
        if not isinstance(key, str) or not PREF_KEY.fullmatch(key):
            raise ApiError(400, "设置项无效")
        settings = self.store.settings(session.name)
        prefs = dict(settings.get("prefs") or {}) if isinstance(settings.get("prefs"), dict) else {}
        prefs.pop(key, None)
        if data.get("value") is not None:
            prefs[key] = data.get("value")
        prefs = normalise_prefs(prefs)
        if data.get("value") is not None and key not in prefs:
            raise ApiError(400, "设置值无效")
        settings["prefs"] = prefs
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True})

    async def save_settings(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        data = await self._json(request)
        visible = self.visible_widgets(session)
        stored = merge_saved(self.store.settings(session.name), data, visible)
        self.store.save_settings(session.name, stored)
        return web.json_response({"ok": True, "settings": normalise_settings(stored, visible)})
