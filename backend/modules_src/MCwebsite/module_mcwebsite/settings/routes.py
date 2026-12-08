"""/api/settings: theme, 3D viewer and page layout (synced per account)."""
from __future__ import annotations

from aiohttp import web

from ..widgets.catalog import merge_saved, normalise_settings


class SettingsRoutes:
    """/api/settings (the custom CSS routes are in css/)."""

    def visible_widgets(self, role: str) -> list:
        from ..widgets.catalog import available

        return available(role, self._integrations(), self.map_available(),
                         css=self.options.allow_css, leaderboard=self.leaderboard_tier(),
                         birthday=self.options.birthdays_enabled) + self.extension_widgets(role)

    async def save_settings(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        data = await self._json(request)
        visible = self.visible_widgets(session.role)
        stored = merge_saved(self.store.settings(session.name), data, visible)
        self.store.save_settings(session.name, stored)
        return web.json_response({"ok": True, "settings": normalise_settings(stored, visible)})
