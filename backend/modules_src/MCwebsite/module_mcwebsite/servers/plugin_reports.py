"""web.plugins of each server, cached briefly: for 关系图's plugin tabs, the map's dynmap check and (through the
website service) module_plugins (插件检测, part of module_MCwebsite before 2.12.0-beta.1)."""
from __future__ import annotations

import asyncio
from typing import Any

from ..core.http import ApiError


def dynmap_addons(plugins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plugins that hook into dynmap (Dynmap-Residence, Dynmap-WorldGuard…)."""
    result = []
    for plugin in plugins:
        if plugin.get("name") in {"dynmap", "MatrixChatBridge"}:  # the bridge only reports dynmap's version
            continue
        depends = {str(d).casefold() for d in [*(plugin.get("depend") or []), *(plugin.get("softDepend") or [])]}
        if "dynmap" in depends:
            result.append({"name": plugin.get("name"), "version": plugin.get("version"),
                           "enabled": bool(plugin.get("enabled"))})
    return result


class PluginReports:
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

    async def dynmap_info(self) -> dict[str, Any]:
        """dynmap and its add-ons on each data server that has dynmap."""
        result = []
        for server in self.data_servers("dynmap"):
            report = await self.server_plugins(server)
            result.append({"id": server["serverId"], "name": server["displayName"],
                           "dynmap": report.get("dynmap") or {},
                           "addons": dynmap_addons([p for p in report.get("plugins") or [] if isinstance(p, dict)])})
        return {"servers": result}
