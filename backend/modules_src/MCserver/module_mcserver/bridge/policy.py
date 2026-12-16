"""What plugins support, the bridge policy / settings they get, module requests and per-kind rooms."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

from websockets.exceptions import ConnectionClosed

from app.config import deep_merge

from ..core.api import PluginRequestError
from ..core.shared import LOGGER

# Sections of the plugin's config.yml the backend may set (plugin_settings).
PLUGIN_SETTING_SECTIONS = frozenset({
    "events", "inbound", "relay", "message-format", "placeholderapi", "formatting", "rooms", "binding",
})


class PluginServices:
    """What plugins support, the bridge policy / settings they get, module requests and per-kind rooms."""

    def _features(self, server_id: str) -> set[str]:
        raw = self.server_hello.get(server_id, {}).get("features", [])
        return {str(item) for item in raw} if isinstance(raw, list) else set()

    def _bridge_policy(self, server_id: str | None = None) -> dict[str, Any]:
        policy: dict[str, Any] = {
            "unboundPlayers": {
                "sendChat": self.settings.unbound_send_chat,
                "receiveMessages": self.settings.unbound_receive_messages,
            },
        }
        if server_id is not None:
            policy["settings"] = self.plugin_settings_for(server_id)
            # 1.7.0: behind a connected BungeeCord proxy, chat / join / quit come from the proxy
            policy.update(self._proxy_policy(server_id))
        return policy

    def plugin_settings_for(self, server_id: str) -> dict[str, Any]:
        """config_MCserver.yml plugin_settings: global, then servers.<id> on top.
        Plugins apply them only with bridge.settings-source: backend."""
        raw = self.context.config.get("plugin_settings")
        if not isinstance(raw, dict):
            return {}

        def clean(section: Any, where: str) -> dict[str, Any]:
            if not isinstance(section, dict):
                return {}
            result = {}
            for key, value in section.items():
                if key in PLUGIN_SETTING_SECTIONS and isinstance(value, dict):
                    result[key] = value
                elif (where, key) not in self.plugin_setting_warnings:
                    self.plugin_setting_warnings.add((where, key))
                    LOGGER.warning(
                        "plugin_settings.%s.%s 不是插件可由后台设置的配置段，已忽略（可用：%s）",
                        where, key, "、".join(sorted(PLUGIN_SETTING_SECTIONS)),
                    )
            return result

        servers = raw.get("servers") if isinstance(raw.get("servers"), dict) else {}
        return deep_merge(clean(raw.get("global"), "global"),
                          clean(servers.get(server_id), f"servers.{server_id}"))

    def connected_server_info(self) -> list[dict[str, Any]]:
        result = []
        for server_id in sorted(self.servers):
            server = self.database.get_server(server_id)
            hello = self.server_hello.get(server_id, {})
            integrations = hello.get("integrations")
            try:
                address = str(self.servers[server_id].remote_address[0])
            except (AttributeError, IndexError, TypeError):
                address = ""
            result.append({
                "serverId": server_id,
                "displayName": server.display_name if server is not None else server_id,
                "pluginVersion": str(hello.get("pluginVersion", "")),
                "platform": str(hello.get("platform", "")),
                "features": sorted(self._features(server_id)),
                "integrations": dict(integrations) if isinstance(integrations, dict) else {},
                "address": address,
                # 1.7.0: "proxy" for a BungeeCord proxy; proxiedBy: the connected proxy of its network
                "role": "proxy" if self._is_proxy(server_id) else "server",
                "proxiedBy": self._proxied_by(server_id),
                "relayGroup": server.relay_group if server is not None else "",   # 1.9.0
            })
        return result

    async def plugin_request(
        self, server_id: str, action: str, data: dict[str, Any], timeout: float,
    ) -> dict[str, Any]:
        websocket = self.servers.get(server_id)
        if websocket is None:
            raise PluginRequestError(f"服务器 {server_id} 未连接")
        if "module_request" not in self._features(server_id):
            raise PluginRequestError(f"服务器 {server_id} 的插件版本过旧，不支持此功能")
        request_id = str(uuid.uuid4())
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self.plugin_requests[request_id] = (server_id, future)
        try:
            await self._send_envelope(websocket, "module_request", {
                "requestId": request_id, "action": action, "data": data,
            }, server_id)
            reply = await asyncio.wait_for(future, timeout)
        except ConnectionClosed as error:
            raise PluginRequestError(f"服务器 {server_id} 连接已断开") from error
        except asyncio.TimeoutError as error:
            raise PluginRequestError(f"服务器 {server_id} 响应超时") from error
        finally:
            self.plugin_requests.pop(request_id, None)
        if reply.get("ok") is not True:
            raise PluginRequestError(str(reply.get("error") or "插件拒绝了请求"))
        result = reply.get("data")
        return result if isinstance(result, dict) else {}

    def _accept_plugin_response(self, server_id: str, payload: dict[str, Any]) -> None:
        pending = self.plugin_requests.get(str(payload.get("requestId", "")))
        # Only the server the request went to may answer it.
        if pending is None or pending[0] != server_id or pending[1].done():
            return
        pending[1].set_result(payload)

    def _room_for(self, server_id: str | None, kind: str) -> str:
        if server_id:
            override = self.server_rooms.get(server_id, {}).get(kind)
            if override:
                return override
        return self.config_rooms.get(kind) or self.main_room_id
