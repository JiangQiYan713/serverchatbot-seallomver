"""Player chat / join / quit / death / advancement → Matrix (unbound-player scope)."""
from __future__ import annotations

from html import escape as html_escape
from typing import Any

from app.database import Server
from app.matrix.formatting import plugin_html, plugin_layout
from app.matrix.mentions import (
    avatar_message_content,
    game_chat_content,
    layout_content,
)

from ..connection.protocol import (
    extract_plain_text,
    extract_player_name,
)
from ..core.shared import (
    EVENT_ROOM_KINDS,
    LOGGER,
    UNBOUND_SWITCHES,
    ingame_command,
)


class PlayerEvents:
    """Player chat / join / quit / death / advancement → Matrix (unbound-player scope)."""

    async def _forward_player_event(
        self,
        server: Server,
        message_type: str,
        payload: dict[str, Any],
        message_id: str,
    ) -> None:
        # A proxy's event for one of its sub-servers (1.7.0): labelled with the sub-server, and a
        # binding made on that sub-server counts too.
        from_proxy = bool(payload.get("server")) and self._is_proxy(server.server_id)
        linked = self._link_for(server.server_id, str(payload.get("server", ""))) if from_proxy else None
        if from_proxy and message_type == "player_chat" \
                and self._sub_owns_chat(server.server_id, str(payload.get("server", ""))):
            # 2.10.0: that sub-server's plugin sends this line itself, with its own message-format.
            return
        # A sub-server's own chat behind a proxy: a binding made through the proxy counts too.
        proxy_id = None if from_proxy else self._proxied_by(server.server_id)
        server = self._as_sub_server(server, payload)
        player_name = extract_player_name(payload)
        plain_text = extract_plain_text(payload)
        switch = UNBOUND_SWITCHES.get(message_type)
        if (
            switch is not None
            and not getattr(self.settings, switch[0], False)
            and self.database.get_binding_by_player(player_name, server.server_id) is None
            and (linked is None or self.database.get_binding_by_player(player_name, linked) is None)
            and (proxy_id is None or self.database.get_binding_by_player(player_name, proxy_id) is None)
        ):
            LOGGER.debug(
                "未绑定玩家 %s 的 %s 未转发（unbound_players.%s=false）",
                player_name, message_type, switch[1],
            )
            return
        if message_type == "player_chat":
            handler = self.ingame_commands.get(ingame_command(plain_text.strip()) or "")
            if handler is not None:
                # In-game commands of other modules (e.g. #game) are not chat.
                await handler(server.relay_group, server.server_id, player_name, plain_text.strip())
                return
        if message_type in {"player_join", "player_quit"}:
            if await self._handle_reconnect_guard(
                server, message_type, player_name
            ):
                return
        skin_url = payload.get("skinTexture")
        avatar_mxc_uri = (
            self.avatar_manager.avatar_for(
                player_name, skin_url if isinstance(skin_url, str) else None
            )
            if self._avatar_emotes_enabled()
            else None
        )
        message_html = (
            plugin_html(payload) if self.settings.formatting_enabled else None
        )
        layout = plugin_layout(payload)
        if layout is not None:
            layout_plain, layout_html = layout
            content = layout_content(
                layout_plain,
                layout_html if self.settings.formatting_enabled else None,
                server.display_name,
                player_name,
                avatar_mxc_uri,
                self.avatar_display_mode,
                self._mention_targets(server.relay_group)
                if message_type == "player_chat" else None,
                plain_text,
            )
        elif message_type == "player_join":
            content = avatar_message_content(
                f"[{server.display_name}]{player_name}上线了",
                player_name,
                avatar_mxc_uri,
                self.avatar_display_mode,
            )
        elif message_type == "player_quit":
            content = avatar_message_content(
                f"[{server.display_name}]{player_name}下线了",
                player_name,
                avatar_mxc_uri,
                self.avatar_display_mode,
            )
        elif message_type == "player_chat":
            content = game_chat_content(
                server.display_name,
                player_name,
                plain_text,
                self._mention_targets(server.relay_group),
                avatar_mxc_uri,
                self.avatar_display_mode,
                message_html=message_html,
            )
        else:
            fallback = f"{player_name} 触发了 {message_type}"
            content = avatar_message_content(
                f"[{server.display_name}]{plain_text or fallback}",
                player_name,
                avatar_mxc_uri,
                self.avatar_display_mode,
                body_html=(
                    html_escape(f"[{server.display_name}]") + message_html
                    if message_html and plain_text
                    else None
                ),
            )
        # Reusing the Minecraft envelope ID as Matrix transaction ID makes a
        # retry idempotent at the homeserver as well as in our SQLite ledger.
        matrix_down = getattr(self.context, "matrix_connected", True) is False
        if matrix_down:
            # shell 2.12.0-beta.23+: Matrix is being retried; the event is not sent there (like
            # while the bot is offline), but the other game servers still get the chat.
            if not getattr(self, "_matrix_down_noted", False):
                self._matrix_down_noted = True
                LOGGER.warning("Matrix 未连接：游戏里的消息暂不转发到 Matrix（跨服转发照常），连接恢复后继续。")
        elif getattr(self, "_matrix_down_noted", False):
            self._matrix_down_noted = False
        if server.relay_group == self.context.relay_group and not matrix_down:
            await self._send_room_content(
                content,
                transaction_id=message_id,
                room_id=self._room_for(
                    server.server_id, EVENT_ROOM_KINDS.get(message_type, "chat")
                ),
            )
        if message_type == "player_chat":
            await self._relay_player_chat(
                server, payload, player_name, plain_text, message_id
            )

    def _avatar_emotes_enabled(self) -> bool:
        return (
            self.settings.avatar_enabled
            and self.avatar_display_mode == "emote"
        )
