"""Matrix room messages → game."""
from __future__ import annotations

import uuid
from typing import Any

from nio import MatrixRoom

from app.matrix.formatting import matrix_event_html
from app.matrix.mentions import (
    replace_matrix_mentions,
)

from ..core.shared import (
    LOGGER,
)


class MatrixInbound:
    """Matrix room messages → game."""

    async def _on_room_text(self, room: MatrixRoom, event: Any, text: str) -> None:
        if self._matrix_ignored(event.sender):
            LOGGER.debug("忽略 %s 的消息（matrix.ignored_users）", event.sender)
            return
        await self._maybe_remind_unbound(event.sender)
        if len(text) > self.settings.max_matrix_message_length:
            await self._send_user_notice(
                event.sender,
                f"消息超过 {self.settings.max_matrix_message_length} 个字符，未发送到服务器。",
                use_command_thread=False,
            )
            return
        LOGGER.info("[Matrix -> MC] %s: %s", event.sender, text)
        await self._push_to_minecraft(room.room_id, event, text)

    async def _on_room_media(self, room: MatrixRoom, event: Any, label: str) -> None:
        if self._matrix_ignored(event.sender):
            LOGGER.debug("忽略 %s 发送的 %s（matrix.ignored_users）", event.sender, label)
            return
        await self._maybe_remind_unbound(event.sender)
        LOGGER.info("[Matrix -> MC] %s 发送了 %s", event.sender, label)
        await self._push_to_minecraft(room.room_id, event, label)

    async def _push_to_minecraft(self, room_id: str, event: Any, body: str) -> None:
        mentioned_ids = self._matrix_mentioned_user_ids(event)
        targets = self._connected_servers_in_group(self.context.relay_group)
        for server_id, websocket in targets.items():
            display_names = {
                matrix_id: self._matrix_display_for_server(matrix_id, server_id)
                for matrix_id in mentioned_ids
            }
            payload = {
                "roomId": room_id,
                "eventId": event.event_id,
                "sender": event.sender,
                "senderDisplayName": self._matrix_display_for_server(
                    event.sender, server_id
                ),
                "body": replace_matrix_mentions(body, mentioned_ids, display_names),
            }
            if self.settings.formatting_enabled:
                formatted = matrix_event_html(event, display_names)
                if formatted:
                    payload["formattedBody"] = formatted
            await self._send_to_server(
                server_id, websocket, "matrix_message", payload
            )

    async def broadcast_bot_message(self, group: str, sender_name: str, body: str) -> None:
        event_id = str(uuid.uuid4())
        for server_id, websocket in self._connected_servers_in_group(group).items():
            await self._send_to_server(server_id, websocket, "matrix_message", {
                "roomId": self.main_room_id,
                "eventId": event_id,
                "sender": self.context.bot_user_id,
                "senderDisplayName": sender_name,
                "body": body,
            })

    async def tell_server(self, server_id: str, sender_name: str, body: str) -> None:
        websocket = self.servers.get(server_id)
        if websocket is None:
            return
        await self._send_to_server(server_id, websocket, "matrix_message", {
            "roomId": self.main_room_id,
            "eventId": str(uuid.uuid4()),
            "sender": self.context.bot_user_id,
            "senderDisplayName": sender_name,
            "body": body,
        })
