"""Shell Matrix commands: #help, #module, #admin."""
from __future__ import annotations

from nio import (
    MatrixRoom,
    RoomMessageText,
)

from .commands import LOGGER, MATRIX_ID_PATTERN


class ShellCommands:
    """Shell Matrix commands: #help, #module, #admin."""

    async def _send_command_help(self, room: MatrixRoom, requester: str) -> None:
        role = self.admin_role(room, requester)
        lines = [
            "📖 MatrixChatBridge 指令帮助",
            "# 与 ! 前缀等价",
            "",
            "【外壳】",
            "#help  查看本帮助",
        ]
        for loaded in self.modules:
            if loaded.instance is None or loaded.state in {"failed", "stopped"}:
                continue
            try:
                module_lines = loaded.instance.help_lines(role)
            except Exception:
                LOGGER.exception("模块 %s 生成帮助失败", loaded.source.name)
                continue
            if module_lines:
                lines.extend(["", f"【模块 {loaded.source.name}】", *module_lines])
        if role is not None:
            lines.extend([
                "",
                f"【外壳管理 · 当前角色 {role}】",
                "#module  查看已加载模块、版本与命令",
                "#admin list  查看机器人管理员名单",
            ])
        if role == "owner":
            lines.extend([
                "",
                "【管理员身份管理 · 仅 owner】",
                "#admin add <Matrix ID> <owner|admin>  登记或修改管理员",
                "#admin remove <Matrix ID>  移除管理员",
                "#admin help  查看管理员身份管理简表",
            ])
        elif role == "admin":
            lines.append("管理员增删仅限 owner 操作。")
        await self.send_user_notice(requester, "\n".join(lines))

    async def _handle_module_command(self, room: MatrixRoom, requester: str) -> None:
        if self.admin_role(room, requester) is None:
            await self.send_admin_denied(requester)
            return
        await self.send_user_notice(requester, "\n".join(self.module_summary_lines()))

    async def _handle_admin_command(
        self, room: MatrixRoom, event: RoomMessageText, text: str
    ) -> None:
        import shlex

        role = self.admin_role(room, event.sender)
        if role is None:
            await self.send_admin_denied(event.sender)
            return
        try:
            parts = shlex.split(text[1:])
        except ValueError:
            await self.send_user_notice(event.sender, "指令中的引号不完整。")
            return
        action = parts[1].casefold() if len(parts) > 1 else "help"
        if action in {"help", "帮助"}:
            await self.send_user_notice(event.sender, self._admin_command_help())
            return
        if action == "list":
            admins = self.database.all_matrix_admins()
            body = "\n".join(
                f"• {admin.matrix_id} | {admin.role}" for admin in admins
            ) or "• 尚未登记管理员"
            await self.send_user_notice(event.sender, "🛡️ 管理员列表\n" + body)
            return
        if role != "owner":
            await self.send_user_notice(
                event.sender, "只有 owner 可以增加、修改或移除管理员身份。"
            )
            return
        if action == "add" and len(parts) == 4:
            target, target_role = parts[2], parts[3].casefold()
            if not MATRIX_ID_PATTERN.fullmatch(target):
                await self.send_user_notice(
                    event.sender, "Matrix ID 格式无效，应类似 @name:example.org。"
                )
                return
            if target_role not in {"owner", "admin"}:
                await self.send_user_notice(event.sender, "角色只能是 owner 或 admin。")
                return
            try:
                self.database.set_matrix_admin(
                    target, target_role, event.sender, event.event_id
                )
            except ValueError as error:
                await self.send_user_notice(event.sender, str(error))
                return
            await self.send_user_notice(
                event.sender, f"已登记管理员：{target} ({target_role})"
            )
            return
        if action == "remove" and len(parts) == 3:
            target = parts[2]
            try:
                removed = self.database.remove_matrix_admin(
                    target, event.sender, event.event_id
                )
            except ValueError as error:
                await self.send_user_notice(event.sender, str(error))
                return
            message = f"已移除管理员：{target}" if removed else f"未找到管理员：{target}"
            await self.send_user_notice(event.sender, message)
            return
        await self.send_user_notice(event.sender, self._admin_command_help())

    @staticmethod
    def _admin_command_help() -> str:
        return (
            "🛡️ 管理员身份指令\n"
            "!admin list  查看管理员名单\n"
            "!admin add <Matrix ID> <owner|admin>  登记或修改管理员（仅 owner）\n"
            "!admin remove <Matrix ID>  移除管理员（仅 owner）"
        )

    def admin_role(self, room: MatrixRoom, matrix_id: str) -> str | None:
        identity = self.database.get_matrix_admin(matrix_id)
        if identity is None:
            return None
        if room.power_levels.get_user_level(matrix_id) < self.settings.admin_power_level:
            return None
        return identity.role

    async def send_admin_denied(self, requester: str) -> None:
        await self.send_user_notice(
            requester,
            "无机器人管理权限。需要先在后端登记 Matrix ID，"
            f"并具有房间权限等级 {self.settings.admin_power_level} 或以上。",
        )
