"""#avatar (admins)."""
from __future__ import annotations

import shlex

from nio import MatrixRoom, RoomMessageText


class AvatarCommands:
    """#avatar (admins)."""

    async def _handle_avatar_command(
        self, room: MatrixRoom, event: RoomMessageText, text: str
    ) -> None:
        if self.context.admin_role(room, event.sender) is None:
            await self.context.send_admin_denied(event.sender)
            return
        try:
            parts = shlex.split(text[1:])
        except ValueError:
            await self._send_user_notice(event.sender, "指令中的引号不完整。")
            return
        action = parts[1].casefold() if len(parts) > 1 else "status"
        if (action in {"status", "状态"} and len(parts) == 2) or len(parts) == 1:
            await self._send_avatar_status(event.sender)
            return
        if action not in {"on", "off"} or len(parts) != 2:
            await self._send_user_notice(
                event.sender,
                "🖼️ 玩家头像实验功能\n"
                "#avatar status  查看当前状态\n"
                "#avatar on  开启实验性内嵌头像\n"
                "#avatar off  关闭并使用跨客户端兼容文本",
            )
            return
        if action == "on" and not self.settings.avatar_enabled:
            await self._send_user_notice(
                event.sender,
                "头像功能已被服务器环境变量 AVATAR_ENABLED=false 禁用。",
            )
            return

        async with self.avatar_mode_lock:
            requested_mode = "emote" if action == "on" else "text"
            if self.avatar_display_mode == requested_mode:
                await self._send_avatar_status(event.sender)
                return
            if requested_mode == "emote":
                await self.avatar_manager.start()
                self.avatar_display_mode = "emote"
            else:
                self.avatar_display_mode = "text"
                await self.avatar_manager.close()
            self.database.set_setting("avatar_display_mode", requested_mode)

        if requested_mode == "emote":
            await self._send_user_notice(
                event.sender,
                "已开启实验性玩家头像。支持 Matrix 自定义表情的客户端会显示头像；"
                "部分 Element X 版本仍可能显示降级文字。设置已持久保存。",
            )
        else:
            await self._send_user_notice(
                event.sender,
                "已关闭实验性玩家头像，恢复跨客户端兼容文本。设置已持久保存。",
            )

    async def _send_avatar_status(self, requester: str) -> None:
        if not self.settings.avatar_enabled:
            status = "不可用（AVATAR_ENABLED=false）"
        elif self._avatar_emotes_enabled():
            status = "开启（实验性自定义表情模式）"
        else:
            status = "关闭（跨客户端兼容文本模式）"
        await self._send_user_notice(
            requester,
            "🖼️ 玩家头像显示\n"
            f"状态：{status}\n"
            "切换：#avatar on 或 #avatar off",
        )
