"""Cross-server relay and @mentions."""
from __future__ import annotations

from typing import Any

from websockets.asyncio.server import ServerConnection

from app.database import Server
from app.matrix.mentions import (
    MentionTarget,
)


class ChatRelay:
    """Cross-server relay and @mentions."""

    async def _relay_player_chat(
        self,
        source_server: Server,
        original_payload: dict[str, Any],
        player_name: str,
        body: str,
        message_id: str,
    ) -> None:
        targets = self._connected_servers_in_group(source_server.relay_group)
        targets.pop(source_server.server_id, None)
        # A sub-server's own chat (2.10.0): its proxy already relays it between the sub-servers.
        proxy_id = self._proxied_by(source_server.server_id)
        if proxy_id is not None:
            targets.pop(proxy_id, None)
        if not targets:
            return
        relay_payload = {
            "source": {
                "kind": "minecraft",
                "serverId": source_server.server_id,
                "displayName": source_server.display_name,
            },
            "author": {
                "id": str(original_payload.get("playerUuid", "")),
                "displayName": player_name,
            },
            "body": body,
            "route": source_server.relay_group,
            "hop": 1,
        }
        for target_id, websocket in targets.items():
            await self._send_to_server(
                target_id,
                websocket,
                "relay_message",
                relay_payload,
                message_id=message_id,
            )

    def _connected_servers_in_group(
        self, relay_group: str
    ) -> dict[str, ServerConnection]:
        result: dict[str, ServerConnection] = {}
        # Sub-servers of a connected proxy get group messages through the proxy (1.7.0).
        proxied = self._proxied_ids()
        for server_id, websocket in list(self.servers.items()):
            if server_id in proxied:
                continue
            server = self.database.get_server(server_id)
            if server and server.enabled and server.relay_group == relay_group:
                result[server_id] = websocket
        return result

    def _mention_targets(self, relay_group: str) -> list[MentionTarget]:
        servers = {
            server.server_id: server
            for server in self.database.all_servers()
            if server.enabled and server.relay_group == relay_group
        }
        candidates: dict[str, dict[str, str]] = {}

        def add(reference: str, matrix_id: str) -> None:
            candidates.setdefault(reference.casefold(), {})[matrix_id] = reference

        for binding in self.database.all_bindings():
            if binding.scope_id == "*":
                add(binding.player_id, binding.matrix_id)
                for server_id in servers:
                    add(f"{server_id}:{binding.player_id}", binding.matrix_id)
            elif binding.server_id in servers:
                add(binding.player_id, binding.matrix_id)
                add(
                    f"{binding.server_id}:{binding.player_id}",
                    binding.matrix_id,
                )
        targets: list[MentionTarget] = []
        for by_matrix in candidates.values():
            if len(by_matrix) == 1:
                matrix_id, reference = next(iter(by_matrix.items()))
                targets.append(MentionTarget(reference, matrix_id))
        return targets

    def _matrix_display_for_server(self, matrix_id: str, server_id: str) -> str:
        binding = self.database.get_binding_by_matrix(matrix_id, server_id)
        if binding is not None:
            return binding.player_id
        target = self.database.get_server(server_id)
        group_servers = {
            server.server_id
            for server in self.database.all_servers()
            if target and server.enabled and server.relay_group == target.relay_group
        }
        alternatives = [
            item
            for item in self.database.get_bindings_by_matrix(matrix_id)
            if item.scope_id == "*" or item.server_id in group_servers
        ]
        if alternatives:
            item = alternatives[0]
            return item.player_id if item.scope_id == "*" else f"{item.server_id}:{item.player_id}"
        return matrix_id

    @staticmethod
    def _matrix_mentioned_user_ids(event: Any) -> list[str]:
        source = getattr(event, "source", {})
        content = source.get("content", {}) if isinstance(source, dict) else {}
        mentions = content.get("m.mentions", {}) if isinstance(content, dict) else {}
        user_ids = mentions.get("user_ids", []) if isinstance(mentions, dict) else []
        if not isinstance(user_ids, list):
            return []
        return [item for item in user_ids if isinstance(item, str)]
