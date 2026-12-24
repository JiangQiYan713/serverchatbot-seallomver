"""Which Minecraft servers the site talks to and plugin requests to them."""
from __future__ import annotations

import time
from typing import Any

from ..config.options import REQUIRED_PLUGINS
from ..core.http import (
    OVERVIEW_TTL_SECONDS,
    ApiError,
)


class ServerDirectory:
    """Which Minecraft servers the site talks to and plugin requests to them."""

    def _servers(self) -> list[dict[str, Any]]:
        api = self.minecraft()
        return api.servers() if api is not None else []

    def networks(self) -> list[dict[str, Any]]:
        """BungeeCord proxies with their sub-servers (module_MCserver 1.7.0+; else []). Each sub-server
        has a ``state`` (module_MCserver 1.8.3+; derived from the plugin connection before)."""
        api = self.minecraft()
        networks = api.networks() if api is not None and hasattr(api, "networks") else []
        for network in networks:
            for sub in network.get("servers") or []:
                sub.setdefault("state", "ok" if sub.get("pluginOnline") else "no_plugin")
        return networks

    @staticmethod
    def sub_server_view(sub: dict[str, Any]) -> dict[str, Any]:
        """What the widgets show about one sub-server."""
        return {"state": sub.get("state", "unknown"), "pingMs": sub.get("pingMs"), "pingError": sub.get("pingError") or ""}

    def expected_auth_servers(self) -> list[str]:
        """Names of the sub-servers AuthMeBungee lists in authServers (any proxy), in join order."""
        found = []
        for network in self.networks():
            for sub in network.get("servers") or []:
                if sub.get("authServer"):
                    priority = sub.get("priority", -1)
                    found.append((priority if isinstance(priority, int) and priority >= 0 else 999,
                                  str(sub.get("displayName") or sub.get("name"))))
        return [name for _priority, name in sorted(found)]

    def auth_server(self) -> dict[str, Any] | None:
        """The server whose AuthMe checks website passwords, chosen again on every call (servers connect
        in any order after a restart): ``minecraft.server_id``, else the connected server with AuthMe that
        ranks first. A server without AuthMe is only used when there is no BungeeCord network at all
        (then the login page says AuthMe is missing); in a network the website waits for one with AuthMe."""
        servers = self._servers()
        if self.options.server_id:
            return next((s for s in servers if s["serverId"] == self.options.server_id), None)
        servers = [s for s in servers if s.get("role") != "proxy"]   # AuthMe runs on a sub-server
        # 2.7.0: in a BungeeCord network the sub-servers AuthMeBungee lists in authServers first, in
        # the order the proxy sends players to (listeners' priorities); all share one AuthMe database
        rank: dict[str, tuple[int, int]] = {}
        for network in self.networks():
            for sub in network.get("servers") or []:
                if sub.get("serverId"):
                    auth = sub.get("authServer")
                    priority = sub.get("priority", -1)
                    rank[sub["serverId"]] = (0 if auth else 1 if auth is None else 2,
                                             priority if isinstance(priority, int) and priority >= 0 else 999)
        def usable(server: dict[str, Any]) -> tuple[int, int]:
            # a server that can actually answer (new enough plugin, every required plugin) first
            return ("module_request" not in server["features"],
                    sum(1 for name in REQUIRED_PLUGINS if not server["integrations"].get(name)))

        with_authme = sorted((s for s in servers if s["integrations"].get("AuthMe")),
                             key=lambda s: (rank.get(s["serverId"], (1, 999)), usable(s)))
        if with_authme:
            return with_authme[0]
        if self.networks():
            return None
        return servers[0] if servers else None

    def login_state(self) -> tuple[bool, str]:
        """(password login possible, reason shown when it is not)."""
        api = self.minecraft()
        if api is None:
            return False, "后台没有加载 module_MCserver，暂时只能以游客身份进入。"
        server = self.auth_server()
        if server is None:
            if self.options.server_id:
                wanted = f"服务器 {self.options.server_id}"
            elif self.expected_auth_servers():
                wanted = f"认证子服 {'、'.join(self.expected_auth_servers())}"
            elif self.networks():
                wanted = "装有 AuthMe 的子服"
            else:
                wanted = "MC 服务器"
            return False, f"{wanted}当前没有连接到后台，暂时只能以游客身份进入。"
        if "module_request" not in server["features"]:
            return False, f"{server['displayName']} 的插件版本过旧（需要 1.1.0+），暂时只能以游客身份进入。"
        missing = [name for name in REQUIRED_PLUGINS if not server["integrations"].get(name)]
        if missing:
            return False, f"{server['displayName']} 缺少必选插件 {'、'.join(missing)}，暂时只能以游客身份进入。"
        return True, ""

    async def _request(
        self, server_id: str, action: str, data: dict[str, Any], timeout: float = 10
    ) -> dict[str, Any]:
        api = self.minecraft()
        if api is None:
            raise ApiError(503, "后台没有加载 module_MCserver")
        try:
            return await api.request(server_id, action, data, timeout=timeout)
        except api.RequestError as error:
            raise ApiError(503, str(error)) from error

    def _known_servers(self) -> list[dict[str, Any]]:
        """Every server MCserver has seen (also offline ones), for their names."""
        api = self.minecraft()
        method = getattr(api, "known_servers", None) if api is not None else None
        try:
            return list(method()) if method is not None else []
        except Exception:  # noqa: BLE001
            return []

    def data_servers(self, integration: str = "") -> list[dict[str, Any]]:
        """Connected servers whose plugin answers website requests: all of
        them, or those in minecraft.data_servers. With ``integration``,
        only servers where that plugin is installed."""
        allowed = set(self.options.data_servers)
        result = []
        servers = self._servers()
        # A BungeeCord proxy only answers what it has itself (2.6.0): skins when SkinsRestorer runs
        # on the proxy, and then the sub-servers' SkinsRestorer (in proxy mode) is not asked.
        proxies = [s for s in servers if s.get("role") == "proxy"]
        if integration and any(s["integrations"].get(integration) for s in proxies) and integration == "SkinsRestorer":
            servers = proxies
        for server in servers:
            if "module_request" not in server["features"]:
                continue
            if server.get("role") == "proxy" and not (integration and server["integrations"].get(integration)):
                continue
            if allowed and server["serverId"] not in allowed and server["serverId"] != self.options.server_id:
                continue
            if integration and not server["integrations"].get(integration):
                continue
            result.append(server)
        auth = self.auth_server()
        # The authentication server first, then the others by name.
        result.sort(key=lambda s: (auth is None or s["serverId"] != auth["serverId"], s["displayName"]))
        return result

    def server_for(self, server_id: str | None, integration: str = "",
                   preferred: str = "") -> dict[str, Any]:
        """The server a request is about: ``?server=`` when given (it must be
        a data server, with ``integration`` installed), else ``preferred``,
        else the authentication server, else the first data server."""
        candidates = self.data_servers(integration)
        if server_id:
            found = next((s for s in candidates if s["serverId"] == server_id), None)
            if found is None:
                raise ApiError(404, "没有这台服务器" + (f"，或它没有安装 {integration}" if integration else ""))
            return found
        if not candidates:
            raise ApiError(503, "没有已连接的服务器" + (f"装有 {integration}" if integration else ""))
        for wanted in (preferred, self.options.server_id, (self.auth_server() or {}).get("serverId")):
            found = next((s for s in candidates if wanted and s["serverId"] == wanted), None)
            if found is not None:
                return found
        return candidates[0]

    def _integrations(self) -> dict[str, Any]:
        """Companion plugins installed on any data server (name → version)."""
        result: dict[str, Any] = {}
        proxies = [s for s in self._servers() if s.get("role") == "proxy"]
        for server in [self.auth_server(), *self.data_servers(), *proxies]:
            for name, version in ((server or {}).get("integrations") or {}).items():
                if version and not result.get(name):
                    result[name] = version
        return result

    async def _overview_data(self, server: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]] | None:
        server = server or self.auth_server()
        if server is None or "module_request" not in server["features"]:
            return None
        cached = self._overview.get(server["serverId"])
        if cached and time.time() - cached[0] < OVERVIEW_TTL_SECONDS:
            return server["displayName"], cached[1]
        data = await self._request(server["serverId"], "web.overview", {})
        self._overview[server["serverId"]] = (time.time(), data)
        return server["displayName"], data
