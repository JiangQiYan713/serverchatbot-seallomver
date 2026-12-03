"""/api/widget/{id}: the data behind each dashboard widget."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from aiohttp import web

from ..config.options import REQUIRED_PLUGINS
from ..core.http import (
    ROLE_NAMES,
    ApiError,
)
from ..core.records import Session
from ..widgets.catalog import BY_ID, allowed


class WidgetRoutes:
    """/api/widget/{id}: the data behind each dashboard widget."""

    async def widget(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request))
        widget = BY_ID.get(request.match_info["id"])
        # Unknown and forbidden widgets look the same to the browser.
        if widget is None or not allowed(widget, session.role):
            raise ApiError(404, "没有这个组件")
        if widget.requires and not self._integrations().get(widget.requires):
            raise ApiError(404, "没有这个组件")
        handler = getattr(self, f"_widget_{widget.id}")
        return web.json_response(await handler(session))

    async def _widget_server(self, session: Session) -> dict[str, Any]:
        servers = [{"name": s["displayName"], "online": True} for s in self._servers()]
        overview = await self._overview_data()
        result: dict[str, Any] = {"servers": servers}
        if overview is not None:
            name, data = overview
            result.update({
                "server": name,
                "onlineCount": data.get("onlineCount", 0),
                "maxPlayers": data.get("maxPlayers", 0),
                "version": data.get("minecraftVersion", ""),
            })
        return result

    async def _widget_account(self, session: Session) -> dict[str, Any]:
        server = self.auth_server()
        if server is None:
            raise ApiError(503, "MC 服务器当前没有连接")
        placeholders = dict(self.options.placeholders)
        for plugin, values in self.options.integration_placeholders.items():
            if server["integrations"].get(plugin):
                placeholders.update(values)
        info = await self._request(
            server["serverId"], "web.player", {"player": session.name, "placeholders": placeholders}
        )
        api = self.minecraft()
        matrix_id = api.binding_for_player(server["serverId"], session.name) if api else None
        values = info.get("placeholders") or {}
        source = info.get("placeholderSource", "online" if info.get("online") else "offline")
        cached_at = None
        if source == "online" and values:
            self.store.cache_player(session.name, {"placeholders": values})
        else:
            # Offline, many expansions cannot answer (even for a player
            # loaded by OpenInv, some only look at online players): a value
            # that is empty or still the raw %variable% is replaced by what
            # the expansion said the last time the player was online.
            cached = self.store.cached_player(session.name)
            remembered = (cached[0].get("placeholders") or {}) if cached else {}
            for key, template in placeholders.items():
                if values.get(key) in {None, "", template} and remembered.get(key) not in {None, "", template}:
                    values = {**values, key: remembered[key]}
                    cached_at = int(cached[1] * 1000) if cached else None
        return {
            "server": server["displayName"],
            "name": info.get("name", session.name),
            "uuid": info.get("uuid", session.uuid),
            "online": bool(info.get("online")),
            "op": bool(info.get("op")),
            "role": ROLE_NAMES[session.role],
            "world": info.get("world"),
            "firstPlayed": info.get("firstPlayed"),
            "lastPlayed": info.get("lastPlayed"),
            "matrixId": matrix_id,
            "placeholders": values,
            "placeholderSource": source,
            "placeholdersCachedAt": cached_at,
            "offlineAccount": bool(info.get("offlineAccount")),
        }

    async def _widget_skin(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, **(await self._skin_library(session))}

    async def _widget_inventory(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, "openInv": bool(self._integrations().get("OpenInv"))}

    async def _widget_inventories(self, session: Session) -> dict[str, Any]:
        overview = await self._overview_data()
        online = [p["name"] for p in (overview[1].get("players") or [])] if overview else []
        return {"online": online, "openInv": bool(self._integrations().get("OpenInv"))}

    async def _widget_map(self, session: Session) -> dict[str, Any]:
        return {"url": self.options.dynmap_url}

    async def _widget_online(self, session: Session) -> dict[str, Any]:
        overview = await self._overview_data()
        if overview is None:
            raise ApiError(503, "MC 服务器当前没有连接")
        name, data = overview
        return {"server": name, **data}

    async def _widget_plugins(self, session: Session) -> dict[str, Any]:
        return {"servers": [
            {"name": s["displayName"], "serverId": s["serverId"], "plugin": s["pluginVersion"],
             "platform": s["platform"], "integrations": s["integrations"],
             "required": list(REQUIRED_PLUGINS)}
            for s in self._servers()
        ]}

    async def _widget_site(self, session: Session) -> dict[str, Any]:
        return {
            "version": self.version,
            "uptimeSeconds": int(time.time() - self.started),
            "sessions": self.store.session_counts(),
            "recentLogins": [
                {**item, "at": datetime.fromtimestamp(item["at"], timezone.utc).isoformat()}
                for item in self.store.recent_logins(10)
            ],
            "https": self.cert_info(),
        }
