"""/api/widget/{id}: the data behind each dashboard widget."""
from __future__ import annotations

import asyncio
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

    async def _overviews(self) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
        """(server, overview or None) for every data server, asked in parallel."""
        servers = self.data_servers()

        async def one(server):
            try:
                result = await self._overview_data(server)
            except ApiError:
                return server, None
            return server, result[1] if result else None

        return list(await asyncio.gather(*(one(server) for server in servers)))

    async def _widget_server(self, session: Session) -> dict[str, Any]:
        servers = []
        for server, data in await self._overviews():
            servers.append({
                "id": server["serverId"], "name": server["displayName"], "reachable": data is not None,
                "onlineCount": (data or {}).get("onlineCount", 0), "maxPlayers": (data or {}).get("maxPlayers", 0),
                "version": (data or {}).get("minecraftVersion", ""),
            })
        return {"servers": servers, "total": sum(s["onlineCount"] for s in servers)}

    def _placeholders_for(self, server: dict[str, Any]) -> dict[str, str]:
        placeholders = dict(self.options.placeholders)
        for plugin, values in self.options.integration_placeholders.items():
            if server["integrations"].get(plugin):
                placeholders.update(values)
        return placeholders

    async def _server_account(self, session: Session, server: dict[str, Any]) -> dict[str, Any]:
        """One server's view of the player: online state, world, placeholders."""
        placeholders = self._placeholders_for(server)
        try:
            info = await self._request(
                server["serverId"], "web.player", {"player": session.name, "placeholders": placeholders}
            )
        except ApiError as error:
            return {"id": server["serverId"], "name": server["displayName"], "error": error.message}
        values = info.get("placeholders") or {}
        source = info.get("placeholderSource", "online" if info.get("online") else "offline")
        cache_key = f"{server['serverId']}/{session.name}"
        cached_at = None
        if source == "online" and values:
            self.store.cache_player(cache_key, {"placeholders": values})
        else:
            # Offline, many expansions cannot answer (even for a player
            # loaded by OpenInv, some only look at online players): a value
            # that is empty or still the raw %variable% is replaced by what
            # the expansion said the last time the player was online.
            cached = self.store.cached_player(cache_key)
            remembered = (cached[0].get("placeholders") or {}) if cached else {}
            for key, template in placeholders.items():
                if values.get(key) in {None, "", template} and remembered.get(key) not in {None, "", template}:
                    values = {**values, key: remembered[key]}
                    cached_at = int(cached[1] * 1000) if cached else None
        api = self.minecraft()
        return {
            "id": server["serverId"], "name": server["displayName"], "found": bool(info.get("found")),
            "online": bool(info.get("online")), "world": info.get("world"),
            "firstPlayed": info.get("firstPlayed"), "lastPlayed": info.get("lastPlayed"),
            "matrixId": api.binding_for_player(server["serverId"], session.name) if api else None,
            "placeholders": values, "placeholderSource": source, "placeholdersCachedAt": cached_at,
            "uuid": info.get("uuid"), "offlineAccount": bool(info.get("offlineAccount")),
        }

    async def _widget_account(self, session: Session) -> dict[str, Any]:
        servers = self.data_servers()
        if not servers:
            raise ApiError(503, "MC 服务器当前没有连接")
        per_server = list(await asyncio.gather(*(self._server_account(session, s) for s in servers)))
        auth = self.auth_server()
        main = next((s for s in per_server if auth and s["id"] == auth["serverId"]), per_server[0])
        return {
            "name": session.name,
            "uuid": main.get("uuid") or session.uuid,
            "role": ROLE_NAMES[session.role],
            "authServer": auth["displayName"] if auth else "",
            "offlineAccount": main.get("offlineAccount", False),
            "servers": per_server,
        }

    async def _widget_skin(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, **(await self._skin_library(session))}

    def _inventory_servers(self) -> list[dict[str, Any]]:
        return [{"id": s["serverId"], "name": s["displayName"], "openInv": bool(s["integrations"].get("OpenInv"))}
                for s in self.data_servers()]

    async def _widget_inventory(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, "servers": self._inventory_servers()}

    async def _widget_inventories(self, session: Session) -> dict[str, Any]:
        online = []
        for server, data in await self._overviews():
            online += [{"name": p["name"], "server": server["serverId"]} for p in (data or {}).get("players") or []]
        return {"online": online, "servers": self._inventory_servers()}

    async def _widget_map(self, session: Session) -> dict[str, Any]:
        return {"url": self.options.dynmap_url}

    async def _widget_online(self, session: Session) -> dict[str, Any]:
        servers = [{"id": server["serverId"], "name": server["displayName"], **(data or {"error": "无法连接"})}
                   for server, data in await self._overviews()]
        if not servers:
            raise ApiError(503, "MC 服务器当前没有连接")
        return {"servers": servers}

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

    async def _widget_export(self, session: Session) -> dict[str, Any]:
        return self._export_overview(session)

    async def _widget_security(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length,
                "entries": self.store.audit_entries(about=session.name, limit=20)}

    async def _widget_admin(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length,
                "canDelete": session.role == "owner", "entries": self.store.audit_entries(limit=30)}
