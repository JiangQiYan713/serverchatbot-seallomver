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
        nets = [{"id": n["proxyId"], "name": n["displayName"], "online": n["online"], "software": n.get("software", ""),
                 "onlineCount": n["onlineCount"],
                 "servers": [{"name": sub["displayName"], "onlineCount": sub["onlineCount"],
                              "id": sub.get("serverId"), "plugin": bool(sub.get("pluginOnline")),
                              **self.sub_server_view(sub)}
                             for sub in n["servers"]]} for n in networks]
        standalone = sum(s["onlineCount"] for s in servers if s["id"] not in linked)
        # 2.11.0-beta.7: the address players connect with, under a proxy or a server not behind one
        addresses, targets = self.store.server_addresses(), self.address_targets()
        for entry in [*nets, *(s for s in servers if s["id"] not in linked)]:
            entry["address"] = addresses.get(entry["id"], "")
            entry["canEditAddress"] = entry["id"] in targets and self.can_edit_address(session, targets[entry["id"]])
        versions = await asyncio.gather(*(self._proxy_version(n["id"]) for n in nets if n["online"]))
        for net, version in zip([n for n in nets if n["online"]], versions):
            net["version"] = version
        result = {"servers": servers, "networks": nets,
                  "total": standalone + sum(n["onlineCount"] for n in nets if n["online"])}
        if session.ops or session.role == "owner":
            result["history"] = self._registered_offline()
        return result

    async def _proxy_version(self, proxy_id: str) -> dict[str, str]:
        """2.11.0-beta.7: a proxy's software and the client versions it accepts (BungeeCord's game version, e.g.
        "1.8.x-1.21.x"), from its web.plugins (every proxy plugin since 2.6.0), kept for 10 minutes."""
        cache = self.__dict__.setdefault("_proxy_versions", {})
        cached = cache.get(proxy_id)
        if cached and time.time() - cached[0] < 600:
            return cached[1]
        try:
            raw = await self._request(proxy_id, "web.plugins", {}, timeout=8)
        except ApiError:
            return {}
        version = {"software": str(raw.get("server") or "")[:120], "minecraft": str(raw.get("minecraftVersion") or "")[:60]}
        cache[proxy_id] = (time.time(), version)
        return version

    def _registered_offline(self) -> list[dict[str, Any]]:
        """2.9.0, OPs only: servers registered with the backend that are not connected now
        (module_MCserver 1.6.0+ keeps them), newest first."""
        api = self.minecraft()
        if api is None or not hasattr(api, "known_servers"):
            return []
        try:
            known = api.known_servers()
        except Exception:  # noqa: BLE001 - the overview must not fail for this
            return []
        rows = [{"id": s["serverId"], "name": s.get("displayName") or s["serverId"], "lastSeen": s.get("lastSeen"),
                 "enabled": bool(s.get("enabled", True)), "proxy": s.get("role") == "proxy"}
                for s in known if not s.get("online")]
        return sorted(rows, key=lambda r: r["lastSeen"] or "", reverse=True)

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
            "op": bool(info.get("op")), "groups": await self._luckperms_groups(server, session.name),
            # plugin 2.12.0-beta.22: "luckperms" = OP through LuckPerms auto-op (not in ops.json while offline)
            "opSource": "luckperms" if info.get("opSource") == "luckperms" else ("ops" if info.get("op") else None),
            "online": bool(info.get("online")), "world": info.get("world"),
            "firstPlayed": info.get("firstPlayed"), "lastPlayed": info.get("lastPlayed"),
            "matrixId": api.binding_for_player(server["serverId"], session.name) if api else None,
            "placeholders": values, "placeholderSource": source,
            "uuid": info.get("uuid"), "offlineAccount": bool(info.get("offlineAccount")),
        }

    async def _luckperms_groups(self, server: dict[str, Any], name: str) -> dict[str, Any] | None:
        """The player's LuckPerms groups there (plugin 2.7.2+ with LuckPerms), else None."""
        if not (server.get("integrations") or {}).get("LuckPerms"):
            return None
        try:
            answer = await self._request(server["serverId"], "web.groups", {"player": name})
        except ApiError:
            return None   # older plugin, or LuckPerms could not answer
        if not answer.get("installed") or not answer.get("found"):
            return None
        return {"primary": str(answer.get("primary") or ""),
                "groups": [{"name": str(g.get("name", "")), "displayName": str(g.get("displayName") or g.get("name", ""))}
                           for g in answer.get("groups") or [] if isinstance(g, dict)]}

    def _matrix_bindings(self, name: str, servers: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The player's Matrix bindings for the account widget's top rows (stored by the backend)."""
        api = self.minecraft()
        if api is None:
            return []
        names = {s["serverId"]: s["displayName"] for s in self._servers()}
        if hasattr(api, "player_bindings"):
            return [{"matrixId": b["matrixId"], "everywhere": b["scope"] == "*",
                     "server": names.get(b["scope"], b["scope"])} for b in api.player_bindings(name)]
        result = []
        for server in servers:   # older module_MCserver: one lookup per server
            matrix_id = api.binding_for_player(server["serverId"], name)
            if matrix_id:
                result.append({"matrixId": matrix_id, "everywhere": False, "server": server["displayName"]})
        return result

    async def _widget_account(self, session: Session) -> dict[str, Any]:
        servers = self.data_servers()
        if not servers:
            raise ApiError(503, "MC 服务器当前没有连接")
        proxies = [s for s in self._servers() if s.get("role") == "proxy" and (s.get("integrations") or {}).get("LuckPerms")]
        per_server, proxy_groups = await asyncio.gather(
            asyncio.gather(*(self._server_account(session, s) for s in servers)),
            asyncio.gather(*(self._luckperms_groups(p, session.name) for p in proxies)))
        per_server = list(per_server)
        auth = self.auth_server()
        main = next((s for s in per_server if auth and s["id"] == auth["serverId"]), per_server[0])
        return {
            "name": session.name,
            "uuid": main.get("uuid") or session.uuid,
            "role": ROLE_NAMES[session.role],
            "authServer": auth["displayName"] if auth else "",
            "offlineAccount": main.get("offlineAccount", False),
            "servers": per_server,
            # 2.7.2: bindings belong to the account (the backend keeps them), shown once at the top
            "matrix": self._matrix_bindings(session.name, servers),
            "proxies": [{"id": p["serverId"], "name": p["displayName"], "groups": g}
                        for p, g in zip(proxies, proxy_groups) if g is not None],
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


    async def _widget_security(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length,
                "entries": self.store.audit_entries(about=session.name, limit=10),
                "total": self.store.audit_count(about=session.name)}

    async def _widget_admin(self, session: Session) -> dict[str, Any]:
        return {"canChange": self.options.password_change, "minLength": self.options.password_min_length}

    async def _widget_audit(self, session: Session) -> dict[str, Any]:
        return {"canDelete": session.owner, "entries": self.store.audit_entries(limit=10),
                "total": self.store.audit_count(), "securityRecent": self.store.security_count(time.time() - 7 * 86400)}
