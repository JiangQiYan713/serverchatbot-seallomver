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

    def auth_server(self) -> dict[str, Any] | None:
        servers = self._servers()
        if self.options.server_id:
            return next((s for s in servers if s["serverId"] == self.options.server_id), None)
        with_authme = [s for s in servers if s["integrations"].get("AuthMe")]
        return with_authme[0] if with_authme else (servers[0] if servers else None)

    def login_state(self) -> tuple[bool, str]:
        """(password login possible, reason shown when it is not)."""
        api = self.minecraft()
        if api is None:
            return False, "后台没有加载 module_MCserver，暂时只能以游客身份进入。"
        server = self.auth_server()
        if server is None:
            wanted = f"服务器 {self.options.server_id}" if self.options.server_id else "MC 服务器"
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

    def _integrations(self) -> dict[str, Any]:
        server = self.auth_server()
        return server["integrations"] if server else {}

    async def _overview_data(self) -> tuple[str, dict[str, Any]] | None:
        server = self.auth_server()
        if server is None or "module_request" not in server["features"]:
            return None
        cached = self._overview
        if cached and cached[1] == server["serverId"] and time.time() - cached[0] < OVERVIEW_TTL_SECONDS:
            return server["displayName"], cached[2]
        data = await self._request(server["serverId"], "web.overview", {})
        self._overview = (time.time(), server["serverId"], data)
        return server["displayName"], data
