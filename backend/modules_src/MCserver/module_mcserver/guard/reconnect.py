"""Reconnect flood protection and #reconnect."""
from __future__ import annotations

import asyncio
import shlex
import time

from nio import MatrixRoom, RoomMessageText

from app.database import Binding, Server
from app.matrix.mentions import (
    multiline_text_content,
)

from ..core.shared import (
    LOGGER,
    ReconnectActivity,
)


class ReconnectGuard:
    """Reconnect flood protection and #reconnect."""

    async def _handle_reconnect_guard(
        self,
        server: Server,
        message_type: str,
        player_name: str,
        now: float | None = None,
    ) -> bool:
        if not self.settings.reconnect_guard_enabled:
            return False
        key = (server.server_id, player_name.casefold())
        if self.database.refresh_reconnect_mute(
            server.server_id,
            player_name,
            self.settings.reconnect_guard_quiet_seconds,
        ):
            return True

        current_time = time.monotonic() if now is None else now
        activity = self.reconnect_activity.setdefault(
            key, ReconnectActivity()
        )
        cutoff = current_time - self.settings.reconnect_guard_window_seconds
        activity.qualifying_quits = [
            item for item in activity.qualifying_quits if item >= cutoff
        ]
        rapid_cutoff = (
            current_time - self.settings.reconnect_guard_rapid_window_seconds
        )
        activity.rapid_quits = [
            item for item in activity.rapid_quits if item >= rapid_cutoff
        ]

        if message_type == "player_join":
            activity.joined_at = current_time
            return False
        if activity.joined_at is None:
            return False

        session_seconds = current_time - activity.joined_at
        activity.joined_at = None
        is_auth_timeout_session = (
            self.settings.reconnect_guard_min_session_seconds
            <= session_seconds
            <= self.settings.reconnect_guard_max_session_seconds
        )
        is_rapid_session = (
            0
            <= session_seconds
            <= self.settings.reconnect_guard_rapid_max_session_seconds
        )
        if not is_auth_timeout_session and not is_rapid_session:
            activity.qualifying_quits.clear()
            activity.rapid_quits.clear()
            return False

        if is_auth_timeout_session:
            activity.qualifying_quits.append(current_time)
        if is_rapid_session:
            activity.rapid_quits.append(current_time)
        auth_loop = (
            len(activity.qualifying_quits)
            >= self.settings.reconnect_guard_threshold
        )
        rapid_loop = (
            len(activity.rapid_quits)
            >= self.settings.reconnect_guard_rapid_threshold
        )
        if not auth_loop and not rapid_loop:
            return False

        newly_muted = self.database.mute_reconnect_player(
            server.server_id, player_name
        )
        self.reconnect_activity.pop(key, None)
        if newly_muted:
            await self._send_reconnect_warning(server, player_name)
        return True

    async def _send_reconnect_warning(
        self, server: Server, player_name: str
    ) -> None:
        if server.relay_group != self.context.relay_group:
            return
        binding = self.database.get_binding_by_player(
            player_name, server.server_id
        )
        body = (
            "⚠️ 检测到疑似频繁断线或自动重连认证循环\n"
            f"服务器：{server.display_name} ({server.server_id})\n"
            f"玩家：{player_name}\n"
            "该玩家的上线/下线动态已暂时屏蔽，聊天、死亡和成就消息不受影响。\n"
        )
        quiet_text = self._format_duration(
            self.settings.reconnect_guard_quiet_seconds
        )
        if binding is not None:
            await self._send_user_notice(
                binding.matrix_id,
                body
                + "回到电脑并处理登录后，请在聊天室输入：#reconnect clear\n"
                + f"若连续 {quiet_text} 没有新的上下线事件，保护也会自动解除。",
                use_command_thread=False,
            )
            return
        await self._send_room_content(
            multiline_text_content(
                body
                + "该玩家尚未绑定 Matrix 账号，请管理员处理后输入："
                + f"#reconnect clear {server.server_id} {player_name}\n"
                + f"若连续 {quiet_text} 没有新的上下线事件，保护也会自动解除。"
            ),
            use_command_thread=False,
        )

    async def _reconnect_guard_cleanup_loop(self) -> None:
        interval = min(60, self.settings.reconnect_guard_quiet_seconds)
        while True:
            await asyncio.sleep(interval)
            expired = self.database.expire_reconnect_mutes(
                self.settings.reconnect_guard_quiet_seconds
            )
            if expired:
                LOGGER.info("自动解除 %d 项已静默的重连保护", expired)

    async def _handle_reconnect_command(
        self, room: MatrixRoom, event: RoomMessageText, text: str
    ) -> None:
        try:
            parts = shlex.split(text[1:])
        except ValueError:
            await self._send_user_notice(event.sender, "指令中的引号不完整。")
            return
        action = parts[1].casefold() if len(parts) > 1 else "help"
        role = self.context.admin_role(room, event.sender)
        self.database.expire_reconnect_mutes(
            self.settings.reconnect_guard_quiet_seconds
        )

        if action in {"help", "帮助"} and len(parts) == 2:
            await self._send_user_notice(
                event.sender, self._reconnect_command_help(role is not None)
            )
            return
        if action == "status" and len(parts) == 2:
            bindings = self.database.get_bindings_by_matrix(event.sender)
            if not bindings:
                await self._send_user_notice(
                    event.sender,
                    "尚未绑定游戏账号。请先使用 #bind 获取验证码并在游戏内完成绑定。",
                )
                return
            muted = self.database.all_reconnect_mutes()
            lines: list[str] = []
            for binding in bindings:
                matches = [
                    item for item in muted
                    if item.player_id.casefold() == binding.player_id.casefold()
                    and (
                        binding.scope_id == "*"
                        or item.server_id == binding.server_id
                    )
                ]
                scope = "全部服务器" if binding.scope_id == "*" else binding.server_id
                state = (
                    "已屏蔽：" + ", ".join(item.server_id for item in matches)
                    if matches else "正常"
                )
                lines.append(f"• {scope} / {binding.player_id} / {state}")
            await self._send_user_notice(
                event.sender,
                "🔁 我的重连保护状态\n" + "\n".join(lines),
            )
            return
        if action == "clear" and len(parts) == 2:
            bindings = self.database.get_bindings_by_matrix(event.sender)
            if not bindings:
                await self._send_user_notice(
                    event.sender,
                    "尚未绑定游戏账号，无法确认需要解除的玩家。请联系管理员。",
                )
                return
            removed = 0
            for binding in bindings:
                removed += self.database.clear_reconnect_mutes_for_binding(binding)
                self._clear_reconnect_activity_for_binding(binding)
            message = (
                f"已解除 {removed} 项重连保护屏蔽，可以正常显示上下线动态。"
                if removed
                else "你的绑定账号当前没有被重连保护屏蔽。"
            )
            await self._send_user_notice(event.sender, message)
            return
        if action == "list" and len(parts) == 2:
            if role is None:
                await self.context.send_admin_denied(event.sender)
                return
            muted = self.database.all_reconnect_mutes()
            lines = [
                f"• {item.server_id} / {item.player_id} / 最近事件 {item.last_event_at}"
                for item in muted
            ] or ["• 当前没有被屏蔽的玩家"]
            await self._send_user_notice(
                event.sender,
                "🔁 重连保护屏蔽列表\n" + "\n".join(lines),
            )
            return
        if action == "clear" and len(parts) == 4:
            if role is None:
                await self.context.send_admin_denied(event.sender)
                return
            server_id, player_name = parts[2], parts[3]
            removed = self.database.clear_reconnect_mute(
                server_id, player_name
            )
            self.reconnect_activity.pop(
                (server_id, player_name.casefold()), None
            )
            message = (
                f"已解除 {server_id} / {player_name} 的重连保护屏蔽。"
                if removed
                else f"未找到 {server_id} / {player_name} 的重连保护记录。"
            )
            await self._send_user_notice(event.sender, message)
            return
        await self._send_user_notice(
            event.sender, self._reconnect_command_help(role is not None)
        )

    def _clear_reconnect_activity_for_binding(self, binding: Binding) -> None:
        for key in list(self.reconnect_activity):
            server_id, player_id = key
            if player_id != binding.player_id.casefold():
                continue
            if binding.scope_id == "*" or server_id == binding.server_id:
                self.reconnect_activity.pop(key, None)

    def _reconnect_command_help(self, is_admin: bool) -> str:
        quiet_text = self._format_duration(
            self.settings.reconnect_guard_quiet_seconds
        )
        lines = [
            "🔁 自动重连保护",
            "机器人会检测两类异常：短时间内多次快速上线后下线，以及反复上线后约两分钟未认证被踢出。",
            "默认在 60 秒内出现 3 次不超过 30 秒的短会话，或在 10 分钟内出现 2 次 60～180 秒的认证超时会话时触发。",
            "聊天、死亡、成就和账号绑定不受影响。",
            f"屏蔽期间连续 {quiet_text} 没有新的上下线事件时会自动解除。",
            "",
            "【玩家指令】",
            "#reconnect status  查看自己绑定账号的保护状态",
            "#reconnect clear  回到电脑并处理登录后解除自己的屏蔽",
            "#reconnect help  查看本说明",
        ]
        if is_admin:
            lines.extend(
                [
                    "",
                    "【管理员指令】",
                    "#reconnect list  查看所有被屏蔽玩家",
                    "#reconnect clear <服务器> <玩家>  解除指定玩家的屏蔽",
                    "示例：#reconnect clear vanilla Steve",
                ]
            )
        lines.extend(
            [
                "",
                "【注意】",
                "解除前应先确认玩家已经回到电脑并完成密码认证，否则自动重连循环可能再次触发保护。",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _format_duration(seconds: int) -> str:
        if seconds % 60 == 0:
            return f"{seconds // 60} 分钟"
        return f"{seconds} 秒"
