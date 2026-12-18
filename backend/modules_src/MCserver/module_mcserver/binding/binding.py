"""#bind tokens, confirming, unbinding, admin binds, binding queries from plugins."""
from __future__ import annotations

import secrets
import time
from typing import Any

from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from app.database import Binding, BindingConflict
from app.matrix.mentions import (
    bind_token_notice_content,
)

from ..core.shared import (
    LOGGER,
    MATRIX_ID_PATTERN,
    MAX_BINDING_QUERY,
    PLAYER_NAME_PATTERN,
    TOKEN_ALPHABET,
    BindToken,
)


class Bindings:
    """#bind tokens, confirming, unbinding, admin binds, binding queries from plugins."""

    def _binding_scope(self, server_id: str) -> str:
        return "*" if self.settings.binding_mode == "online_uuid" else server_id

    async def _handle_unbind_request(
        self, websocket: ServerConnection, server_id: str, payload: dict[str, Any],
        message_id: str, admin: bool,
    ) -> None:
        player_id = str(payload.get("playerId", "")).strip()
        player_uuid = str(payload.get("playerUuid", "")).strip() or None
        actor = str(payload.get("actor", "")).strip()[:64]
        removed = None
        if player_id:
            removed = self.database.delete_binding(
                self._binding_scope(server_id), player_id, player_uuid
            )
        if removed is None:
            message = f"{player_id or '该玩家'} 当前没有绑定 Matrix 账号。"
        elif admin:
            message = f"已解除 {removed.player_id} 与 {removed.matrix_id} 的绑定。"
        else:
            message = f"已解除与 Matrix 账号 {removed.matrix_id} 的绑定。"
        await self._send_envelope(websocket, "unbind_result", {
            "requestId": message_id,
            "playerId": player_id,
            "playerUuid": player_uuid or "",
            "success": removed is not None,
            "message": message,
        }, server_id)
        if removed is not None:
            LOGGER.info(
                "解除绑定（%s）：%s -/-> %s",
                f"管理员 {actor}" if admin else "玩家本人", removed.matrix_id, removed.player_id,
            )
            await self._push_binding_update(removed, "")
            note = (
                f"服务器 {server_id} 的管理员 {actor or ''} 解除了你与 Minecraft 玩家 {removed.player_id} 的绑定。"
                if admin else
                f"Minecraft 玩家 {removed.player_id} 已在服务器 {server_id} 解除与你的绑定。"
            )
            try:
                await self._send_user_notice(removed.matrix_id, note, use_command_thread=False)
            except Exception:
                LOGGER.exception("发送解绑通知失败")

    async def _handle_admin_bind_request(
        self, websocket: ServerConnection, server_id: str, payload: dict[str, Any],
        message_id: str,
    ) -> None:
        matrix_id = str(payload.get("matrixId", "")).strip()
        player_id = str(payload.get("playerId", "")).strip()
        player_uuid = str(payload.get("playerUuid", "")).strip() or None
        actor = str(payload.get("actor", "")).strip()[:64] or "管理员"
        success = False
        if not MATRIX_ID_PATTERN.fullmatch(matrix_id):
            message = "Matrix ID 格式无效，应类似 @name:example.org。"
        elif not PLAYER_NAME_PATTERN.fullmatch(player_id):
            message = "Minecraft 玩家名格式无效。"
        elif self.settings.binding_mode == "online_uuid" and player_uuid is None:
            message = "正版 UUID 绑定模式需要玩家 UUID：请让该玩家至少进过一次服务器。"
        else:
            previous = self.database.save_binding(
                matrix_id, server_id, player_id, player_uuid,
                self.settings.binding_mode, replace_existing=True,
            )
            success = True
            message = f"已将 {player_id} 绑定到 {matrix_id}。"
            if previous is not None and previous.matrix_id != matrix_id:
                message += f"（原绑定 {previous.matrix_id} 已解除）"
            LOGGER.info("管理员 %s 在 %s 绑定 %s -> %s", actor, server_id, matrix_id, player_id)
            binding = self.database.get_binding_by_player(player_id, server_id)
            if binding is not None:
                await self._push_binding_update(binding, matrix_id)
            try:
                await self._send_user_notice(
                    matrix_id,
                    f"服务器 {server_id} 的 {actor} 已将 Minecraft 玩家 {player_id} 绑定到你的 Matrix 账号。",
                    use_command_thread=False,
                )
            except Exception:
                LOGGER.exception("发送绑定通知失败")
        await self._send_envelope(websocket, "admin_bind_result", {
            "requestId": message_id,
            "playerId": player_id,
            "matrixId": matrix_id,
            "success": success,
            "message": message,
        }, server_id)

    async def _answer_binding_query(
        self, websocket: ServerConnection, server_id: str, payload: dict[str, Any],
        message_id: str,
    ) -> None:
        raw = payload.get("players", [])
        names = [
            str(item).strip() for item in raw if isinstance(item, str) and item.strip()
        ][:MAX_BINDING_QUERY] if isinstance(raw, list) else []
        bindings = []
        for name in names:
            binding = self.database.get_binding_by_player(name, server_id)
            bindings.append({
                "playerId": name,
                "matrixId": binding.matrix_id if binding is not None else "",
            })
        await self._send_envelope(websocket, "binding_info", {
            "requestId": message_id,
            "bindings": bindings,
        }, server_id)

    async def _push_binding_update(self, binding: Binding, matrix_id: str) -> None:
        """Refreshes the plugins' %matrixbridge_bind_id% caches."""
        payload = {"bindings": [{"playerId": binding.player_id, "matrixId": matrix_id}]}
        for server_id, websocket in list(self.servers.items()):
            if binding.scope_id != "*" and binding.server_id != server_id:
                continue
            try:
                await self._send_envelope(websocket, "binding_info", payload, server_id)
            except ConnectionClosed:
                pass

    async def _create_bind_token(self, matrix_id: str) -> None:
        self._remove_expired_bind_tokens()
        token = "".join(secrets.choice(TOKEN_ALPHABET) for _ in range(6))
        self.bind_tokens[token] = BindToken(
            matrix_id=matrix_id,
            expires_at=time.time() + self.settings.bind_token_ttl_seconds,
            thread_root_event_id=(
                self.command_thread.get().root_event_id
                if self.command_thread.get() is not None
                else None
            ),
        )
        current = self.database.get_bindings_by_matrix(matrix_id)
        await self._send_room_content(
            bind_token_notice_content(
                matrix_id,
                token,
                self.settings.bind_token_ttl_seconds,
                "、".join(
                    item.player_id if item.scope_id == "*" else f"{item.server_id}:{item.player_id}"
                    for item in current
                ) or None,
            )
        )

    def _matrix_ignored(self, matrix_id: str) -> bool:
        """matrix.ignored_users (2.10.0): other bots in the room; never reminded or forwarded."""
        return matrix_id in getattr(self.settings, "matrix_ignored_users", ())

    async def _maybe_remind_unbound(self, matrix_id: str) -> None:
        if not getattr(self.settings, "unbound_reminder_enabled", True) or self._matrix_ignored(matrix_id):
            return
        if self.database.get_binding_by_matrix(matrix_id) is not None:
            return
        now = time.monotonic()
        last_time = self.reminder_times.get(matrix_id, 0.0)
        if now - last_time < self.settings.unbound_reminder_cooldown_seconds:
            return
        self.reminder_times[matrix_id] = now
        await self._send_user_notice(
            matrix_id,
            "你还没有绑定 Minecraft 玩家 ID。请发送 !bind 或 #bind 获取验证码，再到游戏中输入 /matrixbind <验证码>。",
            use_command_thread=False,
        )

    async def _confirm_binding(
        self,
        websocket: ServerConnection,
        server_id: str,
        payload: dict[str, Any],
    ) -> None:
        token = str(payload.get("token", ""))
        player_id = str(payload.get("playerId", "")).strip()
        player_uuid = str(payload.get("playerUuid", "")).strip() or None
        self._remove_expired_bind_tokens()
        bind_token = self.bind_tokens.get(token)
        if bind_token is None or not player_id:
            await self._send_bind_result(
                websocket,
                server_id,
                player_id,
                player_uuid,
                False,
                "绑定验证码无效或已经过期，请在 Matrix 房间重新发送 !bind 或 #bind。",
            )
            return

        try:
            self.database.save_binding(
                bind_token.matrix_id,
                server_id,
                player_id,
                player_uuid,
                self.settings.binding_mode,
            )
        except BindingConflict as conflict:
            await self._send_bind_result(
                websocket,
                server_id,
                player_id,
                player_uuid,
                False,
                f"{player_id} 已绑定 Matrix 账号 {conflict.existing.matrix_id}。"
                "一个游戏账号只能绑定一个 Matrix 账号：请先在游戏内输入 "
                "/matrixunbind confirm 解除旧绑定，再重新绑定。",
            )
            return
        except ValueError as error:
            await self._send_bind_result(
                websocket, server_id, player_id, player_uuid, False, f"绑定失败：{error}"
            )
            return
        self.bind_tokens.pop(token, None)
        LOGGER.info("账号绑定成功: %s -> %s", bind_token.matrix_id, player_id)
        await self._send_bind_result(
            websocket,
            server_id,
            player_id,
            player_uuid,
            True,
            f"Matrix 账号 {bind_token.matrix_id} 已成功绑定。",
        )
        await self._send_user_notice(
            bind_token.matrix_id,
            f"已成功绑定 Minecraft 玩家 {player_id}。",
            thread_root_event_id=bind_token.thread_root_event_id,
        )
        binding = self.database.get_binding_by_player(player_id, server_id)
        if binding is not None:
            await self._push_binding_update(binding, bind_token.matrix_id)

    async def _send_bind_result(
        self,
        websocket: ServerConnection,
        server_id: str,
        player_id: str,
        player_uuid: str | None,
        success: bool,
        message: str,
    ) -> None:
        await self._send_envelope(
            websocket,
            "bind_result",
            {
                "playerId": player_id,
                "playerUuid": player_uuid or "",
                "success": success,
                "message": message,
            },
            server_id,
        )

    def _remove_expired_bind_tokens(self) -> None:
        now = time.time()
        self.bind_tokens = {
            token: binding
            for token, binding in self.bind_tokens.items()
            if binding.expires_at > now
        }
