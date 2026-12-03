"""#server (admins)."""
from __future__ import annotations

import shlex

from nio import MatrixRoom, RoomMessageText

from ..core.shared import (
    SERVER_ID_PATTERN,
)


class ServerCommands:
    """#server (admins)."""

    async def _handle_server_command(
        self, room: MatrixRoom, event: RoomMessageText, text: str
    ) -> None:
        try:
            parts = shlex.split(text[1:])
        except ValueError:
            await self._send_user_notice(event.sender, "指令中的引号不完整。")
            return
        if self.context.admin_role(room, event.sender) is None:
            await self.context.send_admin_denied(event.sender)
            return
        action = parts[1].casefold() if len(parts) > 1 else "help"
        if action in {"help", "帮助"}:
            if len(parts) > 3:
                await self._send_user_notice(
                    event.sender,
                    "用法：#server help [子命令]\n"
                    "示例：#server help group",
                )
                return
            topic = parts[2].casefold() if len(parts) == 3 else None
            await self._send_user_notice(
                event.sender, self._server_command_help(topic)
            )
            return
        if action == "list":
            servers = self.database.all_servers()
            if not servers:
                await self._send_user_notice(event.sender, "尚未登记任何服务器。")
                return
            lines = [
                f"{item.server_id} | {item.display_name} | "
                f"{item.relay_group} | {item.game_port or '-'} | "
                f"{'在线' if item.server_id in self.servers else '离线'} | "
                f"{'启用' if item.enabled else '禁用'}"
                for item in servers
            ]
            await self._send_user_notice(
                event.sender,
                "🖥️ 服务器列表\n" + "\n".join(f"• {line}" for line in lines),
            )
            return
        server_id = parts[2] if len(parts) > 2 else ""
        if action in {"info", "status"}:
            await self._send_server_info(event.sender, server_id)
            return
        if action == "audit":
            entries = self.database.recent_audit(server_id or None)
            body = "\n".join(
                f"• {item.created_at} | {item.actor_matrix_id} | {item.server_id} | "
                f"{item.action}: {item.old_value or '-'} → {item.new_value or '-'}"
                for item in entries
            ) or "• 暂无管理记录"
            await self._send_user_notice(event.sender, "📋 服务器管理审计\n" + body)
            return
        if not server_id:
            await self._send_user_notice(event.sender, self._server_command_help())
            return

        field: str
        value: str | int | bool | None
        if action == "rename" and len(parts) >= 4:
            field, value = "display_name_override", " ".join(parts[3:]).strip()
        elif action == "reset-name":
            field, value = "display_name_override", None
        elif action == "port" and len(parts) == 4:
            try:
                port = int(parts[3])
            except ValueError:
                port = 0
            if not 1 <= port <= 65535:
                await self._send_user_notice(event.sender, "端口必须在 1 到 65535 之间。")
                return
            field, value = "game_port_override", port
        elif action == "reset-port":
            field, value = "game_port_override", None
        elif action == "group" and len(parts) == 4:
            if not SERVER_ID_PATTERN.fullmatch(parts[3]):
                await self._send_user_notice(event.sender, "路由组名称格式无效。")
                return
            field, value = "relay_group", parts[3]
        elif action in {"enable", "disable"}:
            field, value = "enabled", action == "enable"
        else:
            await self._send_user_notice(event.sender, self._server_command_help())
            return
        if isinstance(value, str) and not value:
            await self._send_user_notice(event.sender, "名称不能为空。")
            return
        updated = self.database.admin_update_server(
            server_id,
            field,
            value,
            event.sender,
            event.event_id,
            action,
        )
        if not updated:
            await self._send_user_notice(event.sender, f"未知服务器：{server_id}")
            return
        await self._send_user_notice(event.sender, f"已完成：{action} {server_id}")

    async def _send_server_info(self, requester: str, server_id: str) -> None:
        server = self.database.get_server(server_id)
        if server is None:
            await self._send_user_notice(requester, f"未知服务器：{server_id or '-'}")
            return
        body = (
            f"🖥️ 服务器详情 · {server.server_id}\n"
            f"显示名称：{server.display_name}\n"
            f"插件名称：{server.configured_name}\n"
            f"游戏端口：{server.game_port or '-'}\n"
            f"路由组：{server.relay_group}\n"
            f"状态：{'启用' if server.enabled else '禁用'} / "
            f"{'在线' if server.server_id in self.servers else '离线'}\n"
            f"最后连接：{server.last_seen or '-'}\n版本：{server.revision}"
        )
        await self._send_user_notice(requester, body)

    @staticmethod
    def _server_command_help(topic: str | None = None) -> str:
        overview = (
            "🖥️ 服务器管理指令\n"
            "# 与 ! 前缀等价；<参数> 必填，[参数] 可选。\n"
            "【查询】\n"
            "#server list  查看全部已登记服务器\n"
            "#server info <id>  查看单台服务器详情\n"
            "#server audit [id]  查看全部或指定服务器的管理审计\n"
            "【修改】\n"
            "#server rename <id> <名称>  覆盖聊天室显示名称\n"
            "#server reset-name <id>  恢复插件上报的名称\n"
            "#server port <id> <端口>  覆盖展示用游戏端口\n"
            "#server reset-port <id>  恢复插件上报的端口\n"
            "#server group <id> <组>  修改跨服聊天路由组\n"
            "#server enable <id>  启用服务器\n"
            "#server disable <id>  禁用服务器\n"
            "【详细帮助】\n"
            "#server help <子命令>  查看用途、参数、原理、示例和注意事项\n"
            "可查询：list、info、audit、rename、reset-name、port、"
            "reset-port、group、enable、disable\n"
            "示例：#server help group"
        )
        if topic is None:
            return overview

        aliases = {"status": "info", "帮助": "help"}
        topic = aliases.get(topic, topic)
        details = {
            "list": (
                "🖥️ server list 详细帮助\n"
                "【用途】\n列出机器人数据库中已经登记的所有 Minecraft 服务器。\n"
                "【语法】\n#server list  显示服务器列表\n"
                "【输出字段】\n"
                "依次显示 server-id、显示名称、路由组、游戏端口、连接状态和启用状态。\n"
                "【状态区别】\n"
                "在线/离线表示插件当前是否连接机器人；启用/禁用表示机器人是否允许该服务器参与转发。\n"
                "【注意】\n服务器离线不代表已被禁用，两者含义不同。"
            ),
            "info": (
                "🖥️ server info 详细帮助\n"
                "【用途】\n查看一台服务器的完整登记信息和当前状态。\n"
                "【语法】\n#server info <id>  查看指定服务器\n"
                "【参数】\nid：插件配置中的唯一 server-id，不是显示名称。\n"
                "【示例】\n#server info vanilla  查看 vanilla 的详情\n"
                "【输出说明】\n"
                "显示名称可能是管理员覆盖值；插件名称和插件端口是服务器最近一次握手上报的值。"
            ),
            "audit": (
                "📋 server audit 详细帮助\n"
                "【用途】\n查询服务器名称、端口、路由组及启用状态的管理修改记录。\n"
                "【语法】\n"
                "#server audit  查看所有服务器最近的审计记录\n"
                "#server audit <id>  只查看指定服务器\n"
                "【示例】\n#server audit survival  查看 survival 的修改记录\n"
                "【输出字段】\n时间、操作者 Matrix ID、server-id、动作、旧值和新值。"
            ),
            "rename": (
                "✏️ server rename 详细帮助\n"
                "【用途】\n覆盖服务器在聊天室和跨服消息中显示的名称。\n"
                "【语法】\n#server rename <id> <名称>  设置显示名称\n"
                "【参数】\nid：唯一 server-id；名称：允许包含空格。\n"
                "【示例】\n#server rename vanilla 1.21 主服  显示为“1.21 主服”\n"
                "【工作原理】\n只改变机器人数据库中的显示覆盖值，不修改插件 config.yml，也不改变 server-id。\n"
                "【撤销】\n使用 #server reset-name <id> 恢复插件上报名称。"
            ),
            "reset-name": (
                "↩️ server reset-name 详细帮助\n"
                "【用途】\n删除管理员设置的名称覆盖，重新采用插件上报的服务器名称。\n"
                "【语法】\n#server reset-name <id>  恢复插件端名称\n"
                "【示例】\n#server reset-name vanilla  取消 vanilla 的名称覆盖\n"
                "【注意】\n不会修改插件配置；插件下次重连或握手后仍会继续更新其上报名称。"
            ),
            "port": (
                "🔌 server port 详细帮助\n"
                "【用途】\n覆盖机器人展示给管理员看的 Minecraft 游戏端口。\n"
                "【语法】\n#server port <id> <端口>  设置展示端口\n"
                "【参数】\n端口必须是 1 到 65535 的整数。\n"
                "【示例】\n#server port survival 25566  将展示端口设为 25566\n"
                "【工作原理】\n这是元数据覆盖，不会修改 server.properties，不会打开防火墙端口，也不会改变插件连接机器人的 WebSocket 端口。\n"
                "【撤销】\n使用 #server reset-port <id> 恢复插件上报端口。"
            ),
            "reset-port": (
                "↩️ server reset-port 详细帮助\n"
                "【用途】\n删除管理员设置的端口覆盖，重新显示插件最近上报的游戏端口。\n"
                "【语法】\n#server reset-port <id>  恢复插件端口\n"
                "【示例】\n#server reset-port survival  取消 survival 的端口覆盖\n"
                "【注意】\n本指令不会重启服务器，也不会修改任何网络监听。"
            ),
            "group": (
                "🔀 server group 详细帮助\n"
                "【用途】\n决定哪些 Minecraft 服务器属于同一个跨服聊天转发范围。\n"
                "【语法】\n#server group <id> <组>  修改服务器的路由组\n"
                "【参数】\n"
                "id：要修改的唯一 server-id。\n"
                "组：1 到 64 位，只能使用英文字母、数字、下划线、点和连字符。\n"
                "【工作原理】\n"
                "同组服务器会互相收到真实玩家聊天；来源服不会收到自己的回传消息。不同组之间不会跨服转发。\n"
                "只有与 MATRIX_RELAY_GROUP 相同的组会把 Minecraft 消息发送到当前 Matrix 房间，并接收该房间消息。\n"
                "【示例】\n"
                "#server group vanilla main  将 vanilla 加入 main 组\n"
                "#server group minigame games  将 minigame 隔离到 games 组\n"
                "【注意】\n"
                "修改立即写入数据库并影响后续消息，无需重启；不会自动修改插件 config.yml 中的 relay-group，配置不一致时日志会给出警告。"
            ),
            "enable": (
                "✅ server enable 详细帮助\n"
                "【用途】\n允许已登记服务器连接后参与 Matrix 与跨服消息转发。\n"
                "【语法】\n#server enable <id>  启用服务器\n"
                "【示例】\n#server enable creative  启用 creative\n"
                "【注意】\n启用不会启动 Minecraft 进程；服务器插件仍需正常运行并使用正确 token 连接。"
            ),
            "disable": (
                "⛔ server disable 详细帮助\n"
                "【用途】\n阻止指定服务器继续参与机器人消息处理和跨服转发。\n"
                "【语法】\n#server disable <id>  禁用服务器\n"
                "【示例】\n#server disable creative  禁用 creative\n"
                "【影响】\n后续来自该服务器的玩家事件不会被转发；它也不会再作为跨服消息目标。\n"
                "【注意】\n不会关闭 Minecraft 服务器进程，也不会删除服务器、token、绑定或审计数据。"
            ),
        }
        detail = details.get(topic)
        if detail is not None:
            return detail
        return (
            f"未知的 server 子命令：{topic}\n"
            "可查询：list、info、audit、rename、reset-name、port、"
            "reset-port、group、enable、disable\n"
            "示例：#server help group"
        )
