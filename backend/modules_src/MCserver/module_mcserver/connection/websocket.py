"""Plugin WebSocket: authentication, message dispatch, sending envelopes."""
from __future__ import annotations

import hashlib
import secrets
from typing import Any

from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from ..core.shared import (
    LOGGER,
    PLAYER_EVENT_TYPES,
    SERVER_ID_PATTERN,
)
from .protocol import (
    ProtocolError,
    decode,
    encode,
    make_envelope,
)


class PluginConnection:
    """Plugin WebSocket: authentication, message dispatch, sending envelopes."""

    async def _websocket_handler(self, websocket: ServerConnection) -> None:
        request = websocket.request
        auth_header = request.headers.get("Authorization", "")
        if request.path != "/minecraft":
            await websocket.close(code=4004, reason="Not Found")
            return
        server_id = request.headers.get("X-Minecraft-Server-Id", "")
        if not SERVER_ID_PATTERN.fullmatch(server_id):
            await websocket.close(code=4003, reason="Invalid server id")
            return
        server = self.database.get_server(server_id)
        provided_token = (
            auth_header.removeprefix("Bearer ")
            if auth_header.startswith("Bearer ")
            else ""
        )
        provided_hash = hashlib.sha256(provided_token.encode("utf-8")).hexdigest()
        if (
            server is None
            or not server.enabled
            or not secrets.compare_digest(provided_hash, server.token_hash)
        ):
            await websocket.close(code=4001, reason="Unauthorized")
            return

        previous = self.servers.get(server_id)
        self.servers[server_id] = websocket
        self.connection_token_hashes[server_id] = provided_hash
        if previous is not None and previous is not websocket:
            await previous.close(code=4002, reason="Replaced by a new connection")
        LOGGER.info("Minecraft 服务器 %s 已连接", server_id)
        self.database.touch_server(server_id)

        try:
            async for raw_message in websocket:
                if not isinstance(raw_message, str):
                    continue
                await self._process_minecraft_message(websocket, raw_message, server_id)
        except ConnectionClosed:
            pass
        finally:
            if self.servers.get(server_id) is websocket:
                self.servers.pop(server_id, None)
                self.connection_token_hashes.pop(server_id, None)
                self._mark_server_disconnected(server_id)
                if server_id in self.proxy_servers:
                    await self._proxy_disconnected(server_id)
            LOGGER.info("Minecraft 服务器 %s 已断开", server_id)

    async def _process_minecraft_message(
        self, websocket: ServerConnection, raw_message: str, server_id: str
    ) -> None:
        registered = self.database.get_server(server_id)
        if (
            registered is None
            or not registered.enabled
            or not secrets.compare_digest(
                self.connection_token_hashes.get(server_id, ""),
                registered.token_hash,
            )
        ):
            await websocket.close(code=4001, reason="Authorization changed")
            return
        try:
            data = decode(raw_message, server_id)
        except ProtocolError as error:
            LOGGER.warning("忽略来自 %s 的无效协议消息: %s", server_id, error)
            return
        if data["serverId"] != server_id:
            LOGGER.warning(
                "忽略连接 %s 冒充服务器 %s 的消息",
                server_id,
                data["serverId"],
            )
            return

        message_id = data["id"]
        message_type = data["type"]
        payload = data["payload"]

        if message_type == "hello":
            self._validate_hello(server_id, payload)
            await self._apply_room_overrides(server_id, payload)
            self.server_hello[server_id] = payload
            if payload.get("role") == "proxy":
                await self._accept_proxy_servers(server_id, payload.get("subServers"))
            elif server_id in self.proxy_servers:
                await self._proxy_disconnected(server_id)
            if "bridge_policy" in self._features(server_id):
                await self._send_envelope(websocket, "bridge_policy", self._bridge_policy(server_id), server_id)
            if self.settings.update_check_enabled:
                self._spawn(self._report_plugin_version(server_id))
            if payload.get("startup") is True:
                await self._handle_server_startup(server_id, payload)
            else:
                self._mark_server_connected(server_id)
            return
        if message_type == "ping":
            await self._send_envelope(
                websocket, "pong", {"replyTo": message_id}, server_id
            )
            return
        if message_type in {"ack", "pong"}:
            return
        if message_type == "module_response":
            self._accept_plugin_response(server_id, payload)
            return
        if message_type == "proxy_status":
            if self._is_proxy(server_id):
                await self._accept_proxy_servers(server_id, payload.get("subServers"))
            return
        if self._drop_proxied_event(server_id, message_type):
            if message_type in PLAYER_EVENT_TYPES:
                await self._send_ack(websocket, message_id, server_id)
            return
        for prefix, callback in list(self.event_listeners.items()):
            if message_type.startswith(prefix):
                self._spawn(self._call_listener(callback, server_id, message_type, payload))
                return

        source = (
            "minecraft"
            if message_type in PLAYER_EVENT_TYPES
            else f"minecraft:{server_id}"
        )
        if self.database.is_processed(source, message_id):
            if message_type in PLAYER_EVENT_TYPES:
                await self._send_ack(websocket, message_id, server_id)
            return

        try:
            if message_type in PLAYER_EVENT_TYPES:
                server = self.database.get_server(server_id)
                if server is None or not server.enabled:
                    return
                await self._forward_player_event(server, message_type, payload, message_id)
                self.database.mark_processed(source, message_id)
                self.database.touch_server(server_id)
                await self._send_ack(websocket, message_id, server_id)
            elif message_type == "query_list_response":
                await self._send_online_player_response(server_id, payload, message_id)
                self.database.mark_processed(source, message_id)
            elif message_type == "bind_confirm":
                await self._confirm_binding(websocket, server_id, payload)
                self.database.mark_processed(source, message_id)
            elif message_type in {"unbind_request", "admin_unbind_request"}:
                await self._handle_unbind_request(
                    websocket, server_id, payload, message_id,
                    admin=message_type == "admin_unbind_request",
                )
                self.database.mark_processed(source, message_id)
            elif message_type == "admin_bind_request":
                await self._handle_admin_bind_request(websocket, server_id, payload, message_id)
                self.database.mark_processed(source, message_id)
            elif message_type == "binding_query":
                await self._answer_binding_query(websocket, server_id, payload, message_id)
            elif message_type == "server_stopping":
                await self._handle_server_stopping(server_id, payload)
                self.database.mark_processed(source, message_id)
            else:
                LOGGER.warning("忽略来自 %s 的未知消息类型: %s", server_id, message_type)
        except Exception:
            LOGGER.exception("处理来自 %s 的 %s 消息失败", server_id, message_type)

    async def _call_listener(self, callback: Any, server_id: str, message_type: str, payload: dict[str, Any]) -> None:
        try:
            await callback(server_id, message_type, payload)
        except Exception:
            LOGGER.exception("模块处理来自 %s 的 %s 失败", server_id, message_type)

    def _validate_hello(self, server_id: str, payload: dict[str, Any]) -> None:
        server = self.database.get_server(server_id)
        if server is None:
            return
        claimed_name = str(payload.get("serverName", "")).strip()
        claimed_group = str(payload.get("relayGroup", ""))
        raw_port = payload.get("gamePort")
        claimed_port = (
            int(raw_port)
            if isinstance(raw_port, int) and 1 <= raw_port <= 65535
            else None
        )
        if claimed_name:
            self.database.update_server_hello(
                server_id, claimed_name, claimed_port
            )
            server = self.database.get_server(server_id) or server
        if server.display_name_override and claimed_name != server.display_name:
            LOGGER.warning(
                "服务器 %s 使用管理员覆盖名称 %r（插件配置为 %r）",
                server_id,
                server.display_name,
                claimed_name,
            )
        if claimed_group and claimed_group != server.relay_group:
            LOGGER.warning(
                "服务器 %s 的插件路由组 %r 与后台登记路由组 %r 不一致",
                server_id,
                claimed_group,
                server.relay_group,
            )
        LOGGER.info("服务器 %s 握手信息: %s", server_id, payload)

    async def _send_to_server(
        self,
        server_id: str,
        websocket: ServerConnection,
        message_type: str,
        payload: dict[str, Any],
        message_id: str | None = None,
    ) -> None:
        try:
            await websocket.send(
                encode(make_envelope(message_type, payload, server_id, message_id))
            )
        except ConnectionClosed:
            if self.servers.get(server_id) is websocket:
                self.servers.pop(server_id, None)
                self.connection_token_hashes.pop(server_id, None)
                self._mark_server_disconnected(server_id)
            LOGGER.warning("向 Minecraft 服务器 %s 发送消息失败：连接已关闭", server_id)

    async def _send_envelope(
        self,
        websocket: ServerConnection,
        message_type: str,
        payload: dict[str, Any],
        server_id: str,
    ) -> None:
        await websocket.send(encode(make_envelope(message_type, payload, server_id)))

    async def _send_ack(
        self, websocket: ServerConnection, acknowledged_id: str, server_id: str
    ) -> None:
        await self._send_envelope(
            websocket, "ack", {"ackFor": acknowledged_id}, server_id
        )
