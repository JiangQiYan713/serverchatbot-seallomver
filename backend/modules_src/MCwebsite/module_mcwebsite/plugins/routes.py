"""The plugin check widget (OP / owner): every plugin on every server."""
from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session
from .catalog import CATEGORY_NAMES, REQUIRED_BY_ROLE, classify, dynmap_addons, missing_optional
from .latest import code_unchanged, compare


class PluginRoutes:
    """/api/widget/plugins data and POST /api/plugins/check."""

    async def server_plugins(self, server: dict[str, Any]) -> dict[str, Any]:
        """web.plugins of one server (plugin 1.4.0+), cached briefly."""
        cached = self._plugin_reports.get(server["serverId"])
        if cached and asyncio.get_running_loop().time() - cached[0] < 30:
            return cached[1]
        try:
            report = await self._request(server["serverId"], "web.plugins", {})
        except ApiError as error:
            message = error.message
            if "未知请求" in message:
                message = f"插件版本 {server.get('pluginVersion') or '?'} 过旧，列出全部插件需要 1.4.0+"
            return {"error": message}
        self._plugin_reports[server["serverId"]] = (asyncio.get_running_loop().time(), report)
        return report

    def _server_roles(self, networks: list[dict[str, Any]]) -> dict[str, str]:
        """server id → proxy / auth / sub (others are standalone "server")."""
        roles: dict[str, str] = {}
        auth = self.auth_server()
        for network in networks:
            roles[network["proxyId"]] = "proxy"
            for sub in network["servers"]:
                if sub.get("serverId"):
                    is_auth = sub.get("authServer")
                    if is_auth is None:   # no AuthMeBungee on the proxy: the website's login server
                        is_auth = auth is not None and auth["serverId"] == sub["serverId"]
                    roles[sub["serverId"]] = "auth" if is_auth else "sub"
        return roles

    def _plugin_rows(self, report: dict[str, Any], placeholder_plugins: set[str], role: str = "server") -> list[dict[str, Any]]:
        rows = []
        for plugin in report.get("plugins") or []:
            if not isinstance(plugin, dict):
                continue
            category, use = classify(plugin, placeholder_plugins, role)
            latest = self.latest_versions.known(plugin) if self.options.plugins_check_latest else None
            row = {
                "name": plugin.get("name"), "version": plugin.get("version"),
                "enabled": bool(plugin.get("enabled")), "category": category, "use": use,
                "website": plugin.get("website") or "", "authors": plugin.get("authors") or [],
                "description": plugin.get("description") or "",
            }
            if latest and latest.get("version"):
                status = compare(str(plugin.get("version", "")), str(latest["version"]))
                # this project's own plugin: a newer release whose code is the same as the installed one
                since = (latest.get("codeSince") or {}).get("proxy" if role == "proxy" else "paper")
                if status == "outdated" and since and code_unchanged(str(plugin.get("version", "")), since):
                    status = "same_code"
                row["latest"] = {"version": latest["version"], "url": latest.get("url", ""),
                                 "source": latest.get("source", ""), "prerelease": bool(latest.get("prerelease")),
                                 "status": status, "checked": latest.get("checked", 0),
                                 **({"codeSince": since} if since else {})}
            elif latest and latest.get("error"):
                row["latest"] = {"error": latest["error"]}
            if self.options.plugins_check_latest and self.latest_versions.checking(plugin):
                row["checking"] = True
            rows.append(row)
        order = {"required": 0, "optional": 1, "unrelated": 2}
        rows.sort(key=lambda r: (order[r["category"]], str(r["name"]).casefold()))
        return rows

    async def _widget_plugins(self, session: Session) -> dict[str, Any]:
        placeholder_plugins = set(self.options.integration_placeholders)
        # plugin lists are server data: only the servers whose op-list has this player
        # (a BungeeCord proxy: OP of any of its sub-servers)
        networks = self.networks()
        network_of = {n["proxyId"]: n for n in networks}

        def visible(server: dict[str, Any]) -> bool:
            if server.get("role") == "proxy":
                subs = network_of.get(server["serverId"], {}).get("servers") or []
                return session.server_op(server["serverId"]) or any(
                    sub.get("serverId") and session.server_op(sub["serverId"]) for sub in subs)
            return session.server_op(server["serverId"])

        connected = self._servers()
        servers = [s for s in connected if visible(s)]
        roles = self._server_roles(networks)
        # which connected servers have each optional plugin (hello integrations), for the analysis
        have: dict[str, list[str]] = {}
        for other in connected:
            for name, version in (other.get("integrations") or {}).items():
                if version:
                    have.setdefault(name, []).append(other["displayName"])
        reports = await asyncio.gather(*(self.server_plugins(s) for s in servers))
        result = []
        everything: list[dict[str, Any]] = []
        for server, report in zip(servers, reports):
            role = roles.get(server["serverId"], "server")
            entry = {"id": server["serverId"], "name": server["displayName"],
                     "plugin": server.get("pluginVersion", ""), "platform": server.get("platform", ""),
                     "role": server.get("role", "server"), "kind": role}
            if "error" in report:
                entry["error"] = report["error"]
                entry["plugins"] = [
                    {"name": name, "version": version or "", "enabled": bool(version),
                     "category": classify({"name": name}, placeholder_plugins, role)[0],
                     "use": classify({"name": name}, placeholder_plugins, role)[1]}
                    for name, version in (server.get("integrations") or {}).items()
                ]
                # only what the plugin announced on connecting is known: analyse that
                installed = {name for name, version in (server.get("integrations") or {}).items() if version}
                elsewhere = {name: [s for s in names if s != server["displayName"]] for name, names in have.items()}
                entry["missingOptional"] = missing_optional(role, installed, elsewhere)
            else:
                entry["minecraft"] = report.get("minecraftVersion", "")
                entry["software"] = report.get("server", "")
                entry["plugins"] = self._plugin_rows(report, placeholder_plugins, role)
                everything += [p for p in report.get("plugins") or [] if isinstance(p, dict)]
                entry["missingRequired"] = [n for n in REQUIRED_BY_ROLE[role]
                                            if not any(p["name"] == n and p["enabled"] for p in entry["plugins"])]
                installed = {p["name"] for p in entry["plugins"] if p["enabled"]}
                elsewhere = {name: [s for s in names if s != server["displayName"]] for name, names in have.items()}
                entry["missingOptional"] = missing_optional(role, installed, elsewhere)
            result.append(entry)
        # latest versions are only looked up when asked (POST /api/plugins/check), 2.7.0
        checking = sum(1 for p in everything if self.latest_versions.checking(p)) if self.options.plugins_check_latest else 0
        shown = {s["serverId"] for s in servers}
        nets = [{"id": n["proxyId"], "name": n["displayName"], "online": n["online"],
                 "servers": [{"name": sub["name"], "displayName": sub["displayName"], "id": sub.get("serverId"),
                              "plugin": bool(sub.get("pluginOnline")), "priority": sub.get("priority", -1),
                              # its plugin is connected, but the viewer is not OP there (2.7.2)
                              "hidden": bool(sub.get("serverId") and sub.get("pluginOnline") and sub["serverId"] not in shown),
                              "authServer": sub.get("authServer"), **self.sub_server_view(sub)}
                             for sub in n["servers"]]}
                for n in networks if n["proxyId"] in shown or any(sub.get("serverId") in shown for sub in n["servers"])]
        return {"servers": result, "networks": nets, "categories": CATEGORY_NAMES,
                "checkLatest": self.options.plugins_check_latest, "checking": checking}

    async def check_plugins(self, request: web.Request) -> web.StreamResponse:
        """Looks plugins up again, ignoring the cache: all of them, those of one server
        (``{"server": id}``) or one plugin (``{"server": id, "plugin": name}``)."""
        session = await self._refresh_role(self._require(request, player=True))
        try:
            body = await request.json() if request.can_read_body else {}
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        only_server, only_plugin = str(body.get("server") or ""), str(body.get("plugin") or "")
        networks = {n["proxyId"]: n for n in self.networks()}

        def allowed(server: dict[str, Any]) -> bool:
            if session.server_op(server["serverId"]):
                return True
            subs = networks.get(server["serverId"], {}).get("servers") or []
            return any(sub.get("serverId") and session.server_op(sub["serverId"]) for sub in subs)

        servers = [s for s in self._servers() if allowed(s)]
        if only_server:
            servers = [s for s in servers if s["serverId"] == only_server]
        if not servers:
            raise ApiError(403, "只有服务器的 OP 可以检查插件")
        if not self.options.plugins_check_latest:
            raise ApiError(403, "本站关闭了插件最新版本查询（plugins.check_latest）")
        everything = []
        for server in servers:
            report = await self.server_plugins(server)
            everything += [p for p in report.get("plugins") or [] if isinstance(p, dict)
                           and (not only_plugin or p.get("name") == only_plugin)]
        if only_plugin and not everything:
            raise ApiError(404, f"没有找到插件 {only_plugin}")
        started = self.latest_versions.schedule(everything, force=True)
        return web.json_response({"ok": True, "started": started})

    async def dynmap_info(self) -> dict[str, Any]:
        """dynmap and its add-ons on each data server that has dynmap."""
        result = []
        for server in self.data_servers("dynmap"):
            report = await self.server_plugins(server)
            result.append({"id": server["serverId"], "name": server["displayName"],
                           "dynmap": report.get("dynmap") or {},
                           "addons": dynmap_addons([p for p in report.get("plugins") or [] if isinstance(p, dict)])})
        return {"servers": result}
