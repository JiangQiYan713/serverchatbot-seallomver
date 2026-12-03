"""Connected / disconnected state, delayed health notices, quiet windows, server stopping."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

from app.matrix.mentions import (
    multiline_text_content,
)

from ..core.shared import (
    LOGGER,
    ServerHealthState,
)


class ServerHealth:
    """Connected / disconnected state, delayed health notices, quiet windows, server stopping."""

    def _mark_server_connected(self, server_id: str) -> None:
        if not self.settings.server_health_enabled or self.shutting_down:
            return
        state = self.server_health.get(server_id)
        if state is None:
            self.server_health[server_id] = ServerHealthState(connected=True)
            return
        if state.connected:
            return
        state.connected = True
        state.generation += 1
        self._cancel_health_task(state)
        if state.offline_notice_sent:
            self._schedule_health_notice(
                server_id,
                expected_connected=True,
                immediate=state.planned_shutdown,
            )

    def _mark_server_disconnected(self, server_id: str) -> None:
        if not self.settings.server_health_enabled or self.shutting_down:
            return
        state = self.server_health.setdefault(
            server_id, ServerHealthState(connected=True)
        )
        if not state.connected:
            return
        state.connected = False
        state.outage_started_at = time.monotonic()
        state.generation += 1
        self._cancel_health_task(state)
        if not state.offline_notice_sent:
            self._schedule_health_notice(server_id, expected_connected=False)

    @staticmethod
    def _cancel_health_task(state: ServerHealthState) -> None:
        if state.pending_task is not None and not state.pending_task.done():
            state.pending_task.cancel()
        state.pending_task = None

    def _schedule_health_notice(
        self, server_id: str, expected_connected: bool, immediate: bool = False
    ) -> None:
        state = self.server_health[server_id]
        generation = state.generation
        task = asyncio.create_task(
            self._delayed_health_notice(
                server_id, expected_connected, generation, immediate
            ),
            name=f"server-health-{server_id}",
        )
        state.pending_task = task

    async def _delayed_health_notice(
        self,
        server_id: str,
        expected_connected: bool,
        generation: int,
        immediate: bool = False,
    ) -> None:
        current_task = asyncio.current_task()
        try:
            await asyncio.sleep(
                0 if immediate else self.settings.server_health_grace_seconds
            )
            while not self.shutting_down:
                state = self.server_health.get(server_id)
                if (
                    state is None
                    or state.generation != generation
                    or state.connected != expected_connected
                ):
                    return
                remaining = 0 if immediate else (
                    self.settings.server_health_min_notice_interval_seconds
                    - (time.monotonic() - state.last_notice_at)
                )
                if remaining > 0:
                    await asyncio.sleep(remaining)
                    continue
                quiet = 0 if immediate else self._quiet_seconds_remaining()
                if quiet > 0:
                    # Expected outage (e.g. nightly router reboot): hold the
                    # notice and re-check once the window has passed.
                    LOGGER.info(
                        "服务器 %s 连接状态变化处于豁免时段，%d 秒后复查",
                        server_id, int(quiet),
                    )
                    await asyncio.sleep(quiet + 1)
                    continue
                try:
                    await self._send_server_health_notice(
                        server_id, expected_connected, state
                    )
                except Exception:
                    LOGGER.exception(
                        "发送服务器 %s 连接状态通知失败，将稍后重试",
                        server_id,
                    )
                    await asyncio.sleep(30)
                    continue
                state.last_notice_at = time.monotonic()
                if expected_connected:
                    state.offline_notice_sent = False
                    state.outage_started_at = None
                    state.planned_shutdown = False
                else:
                    state.offline_notice_sent = True
                return
        finally:
            state = self.server_health.get(server_id)
            if state is not None and state.pending_task is current_task:
                state.pending_task = None

    def _quiet_seconds_remaining(self) -> float:
        return self.quiet_windows.seconds_remaining(datetime.now(self.timezone))

    async def _send_server_health_notice(
        self,
        server_id: str,
        connected: bool,
        state: ServerHealthState,
    ) -> None:
        server = self.database.get_server(server_id)
        if (
            server is None
            or not server.enabled
            or server.relay_group != self.context.relay_group
        ):
            return
        if connected:
            outage_seconds = max(
                0,
                int(
                    time.monotonic()
                    - (state.outage_started_at or time.monotonic())
                ),
            )
            title = (
                "✅ Minecraft 服务器重启成功"
                if state.planned_shutdown
                else "✅ Minecraft 连接已恢复"
            )
            text = (
                f"{title}\n"
                f"服务器：{server.display_name} ({server.server_id})\n"
                f"中断时长：约 {self._format_duration(outage_seconds)}\n"
                "插件已重新连接机器人后台，消息转发恢复正常。"
            )
        else:
            text = (
                "⚠️ Minecraft 连接异常\n"
                f"服务器：{server.display_name} ({server.server_id})\n"
                f"插件与机器人后台已持续断开至少 {self._format_duration(self.settings.server_health_grace_seconds)}。\n"
                "可发送 #ping 查看实时连接状态。"
            )
        await self._send_room_content(
            multiline_text_content(text),
            use_command_thread=False,
            room_id=self._room_for(server_id, "server_status"),
        )

    async def _handle_server_stopping(
        self, server_id: str, payload: dict[str, Any] | None = None
    ) -> None:
        if self.shutting_down:
            return
        server = self.database.get_server(server_id)
        if (
            server is None
            or not server.enabled
            or server.relay_group != self.context.relay_group
        ):
            return
        state = self.server_health.setdefault(
            server_id, ServerHealthState(connected=True)
        )
        if state.planned_shutdown:
            return
        state.planned_shutdown = True
        state.outage_started_at = time.monotonic()
        state.offline_notice_sent = True
        state.generation += 1
        self._cancel_health_task(state)
        state.last_notice_at = time.monotonic()
        if not self.settings.notify_server_stop:
            return
        payload = payload or {}
        lines = [
            "🔄 Minecraft 服务器正在关闭或重启",
            f"服务器：{server.display_name} ({server.server_id})",
        ]
        uptime = payload.get("uptimeSeconds")
        if isinstance(uptime, int) and uptime >= 0:
            lines.append(f"本次运行：{self._format_duration(uptime)}")
        online = payload.get("onlineCount")
        if isinstance(online, int) and online >= 0:
            lines.append(f"关闭时在线：{online} 人")
        lines.append("聊天转发暂停；若是重启，重新开服后会推送开服报告。")
        await self._send_room_content(
            multiline_text_content("\n".join(lines)),
            use_command_thread=False,
            room_id=self._room_for(server_id, "server_status"),
        )
