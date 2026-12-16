"""/api/widget/{id}: the data behind each dashboard widget."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from aiohttp import web

from ..core.http import (
    ROLE_NAMES,
    ApiError,
)
from ..core.records import Session
from ..widgets.catalog import BY_ID, allowed


def _cross_version(raw: Any) -> dict[str, Any] | None:
    """ViaVersion & co.: the client versions that can join besides the server's own."""
    if not isinstance(raw, dict) or not isinstance(raw.get("plugins"), dict):
        return None
    plugins = {str(k)[:40]: str(v)[:40] for k, v in list(raw["plugins"].items())[:10]}
    result: dict[str, Any] = {"plugins": plugins}
    for key in ("min", "max"):
        if raw.get(key):
            result[key] = str(raw[key])[:40]
    if raw.get("error"):
        result["error"] = str(raw["error"])[:200]
    return result


class WidgetRoutes:
    """/api/widget/{id}: the data behind each dashboard widget."""

    async def widget(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request))
        if request.match_info["id"] not in BY_ID:   # a widget of another module (jcoin…)
            return web.json_response(await self.extension_widget(session, request, request.match_info["id"]))
        widget = BY_ID.get(request.match_info["id"])
        # Unknown and forbidden widgets look the same to the browser.
        if widget is None or not allowed(widget, session.role):
            raise ApiError(404, "没有这个组件")
        if widget.id not in {w.id for w in self.visible_widgets(session)}:
            raise ApiError(404, "没有这个组件")
        handler = getattr(self, f"_widget_{widget.id}")
        if widget.id == "account":
            return web.json_response({**(await handler(session)),
                                      "extra": await self.extension_account_rows(session, request)})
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
                "crossVersion": _cross_version((data or {}).get("crossVersion")),
            })
        networks = self.networks()
        linked = {sub["serverId"]: n["displayName"] for n in networks for sub in n["servers"] if sub.get("serverId")}
        for entry in servers:
            if entry["id"] in linked:
                entry["proxy"] = linked[entry["id"]]
        # BungeeCord networks (2.6.0): every sub-server, also those without the plugin, counted by the proxy
        nets = [{"name": n["displayName"], "online": n["online"], "software": n.get("software", ""),
                 "onlineCount": n["onlineCount"],
                 "servers": [{"name": sub["displayName"], "onlineCount": sub["onlineCount"],
                              "id": sub.get("serverId"), "plugin": bool(sub.get("pluginOnline")),
                              **self.sub_server_view(sub)}
                             for sub in n["servers"]]} for n in networks]
        standalone = sum(s["onlineCount"] for s in servers if s["id"] not in linked)
        return {"servers": servers, "networks": nets,
                "total": standalone + sum(n["onlineCount"] for n in nets if n["online"])}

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
        # Resolved by the plugin exactly like `/papi parse <name>`; a variable
        # PAPI cannot answer for an offline player keeps its %text%.
        values = info.get("placeholders") or {}
        source = info.get("placeholderSource", "online" if info.get("online") else "papi")
        api = self.minecraft()
        return {
            "id": server["serverId"], "name": server["displayName"], "found": bool(info.get("found")),
            "online": bool(info.get("online")), "world": info.get("world"),
            "firstPlayed": info.get("firstPlayed"), "lastPlayed": info.get("lastPlayed"),
            "matrixId": api.binding_for_player(server["serverId"], session.name) if api else None,
            "placeholders": values, "placeholderSource": source,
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
        return {"name": session.name, **(await self._skin_library(session)),
                "serverLibrary": self.options.server_skin_library,
                "skinServers": [{"id": s["serverId"], "name": s["displayName"]}
                                for s in self.data_servers("SkinsRestorer")]}

    async def _widget_css(self, session: Session) -> dict[str, Any]:
        return self.css_overview(session)

    def _inventory_servers(self) -> list[dict[str, Any]]:
        return [{"id": s["serverId"], "name": s["displayName"], "openInv": bool(s["integrations"].get("OpenInv"))}
                for s in self.data_servers()]

    async def _widget_inventory(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, "servers": self._inventory_servers()}

    async def _widget_inventories(self, session: Session) -> dict[str, Any]:
        # other players' inventories: only on the servers whose op-list has this player
        online = []
        for server, data in await self._overviews():
            if session.server_op(server["serverId"]):
                online += [{"name": p["name"], "server": server["serverId"]} for p in (data or {}).get("players") or []]
        return {"online": online,
                "servers": [s for s in self._inventory_servers() if session.server_op(s["id"])]}

    async def _widget_online(self, session: Session) -> dict[str, Any]:
        servers = [{"id": server["serverId"], "name": server["displayName"], **(data or {"error": "无法连接"})}
                   for server, data in await self._overviews() if session.server_op(server["serverId"])]
        if not servers:
            raise ApiError(503, "MC 服务器当前没有连接")
        return {"servers": servers}

    async def _widget_sessions(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, "guest": session.guest, "role": session.role,
                "ownerId": not session.guest and self.is_owner_id(session.name), "elevated": session.owner,
                "opServers": [s["displayName"] for s in self.op_server_list(session)]}

    async def _widget_site(self, session: Session) -> dict[str, Any]:
        return {
            "uptimeSeconds": int(time.time() - self.started),
            "sessions": self.store.session_counts(),
            "recentLogins": [
                {**item, "at": datetime.fromtimestamp(item["at"], timezone.utc).isoformat()}
                for item in self.store.recent_logins(10)
            ],
            "loginTotal": self.store.login_count(),
            "https": self.cert_info(),
        }

    async def _widget_export(self, session: Session) -> dict[str, Any]:
        return self._export_overview(session)

    async def _widget_security(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length,
                "entries": self.store.audit_entries(about=session.name, limit=10),
                "total": self.store.audit_count(about=session.name)}

    async def _widget_admin(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length}

    async def _widget_audit(self, session: Session) -> dict[str, Any]:
        return {"canDelete": session.owner, "entries": self.store.audit_entries(limit=10),
                "total": self.store.audit_count()}
