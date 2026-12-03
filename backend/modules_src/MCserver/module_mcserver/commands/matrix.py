"""Dispatch of this module's Matrix commands and #help lines."""
from __future__ import annotations

from app.modapi import CommandRequest


class MatrixCommands:
    """Dispatch of this module's Matrix commands and #help lines."""

    async def _on_command(self, request: CommandRequest) -> None:
        room, event, text = request.room, request.event, request.text
        command = request.command
        if command == "server":
            await self._handle_server_command(room, event, text)
        elif command == "avatar":
            await self._handle_avatar_command(room, event, text)
        elif command == "reconnect":
            await self._handle_reconnect_command(room, event, text)
        elif command == "ping":
            await self._send_ping_status(event.sender)
        elif command in {"online", "在线榜"}:
            await self._request_online_board(event.sender)
        elif command == "bind":
            await self._create_bind_token(event.sender)
        elif command == "list":
            await self._maybe_remind_unbound(event.sender)
            await self._request_online_players(event.sender)

    def help_lines(self, role: str | None) -> list[str]:
        lines = [
            "#bind  获取游戏账号绑定验证码（一个 Matrix 账号可绑定多个游戏账号）",
            "#list  查看已连接服务器的在线玩家",
            "#online / #在线榜  生成各服累计游玩时长 PNG 榜单",
            "#ping  实测机器人↔插件延迟、玩家 ping、TPS 与 MSPT",
            "#reconnect status  查看自己的重连保护状态",
            "#reconnect clear  处理登录后解除自己的上下线屏蔽",
            "#reconnect help  查看重连保护说明",
            "游戏内：/matrixbind <验证码> 绑定，/matrixunbind confirm 解绑",
        ]
        if role is not None:
            lines.extend([
                "",
                "【服务器管理】",
                "#server list  查看服务器列表",
                "#server info <id>  查看服务器详情",
                "#server rename <id> <名称>  覆盖显示名称",
                "#server reset-name <id>  恢复插件端名称",
                "#server port <id> <端口>  覆盖展示端口",
                "#server reset-port <id>  恢复插件端端口",
                "#server group <id> <组>  修改路由组",
                "#server enable|disable <id>  启用或禁用服务器",
                "#server audit [id]  查看服务器管理审计",
                "#server help [子命令]  查看服务器管理帮助或某项详细说明",
                "#avatar status  查看玩家头像显示模式",
                "#avatar on|off  开关实验性内嵌头像",
                "#reconnect list  查看被重连保护屏蔽的玩家",
                "#reconnect clear <服务器> <玩家>  管理员解除指定玩家",
            ])
        return lines
