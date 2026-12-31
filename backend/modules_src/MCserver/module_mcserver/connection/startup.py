"""hello handling: startup report, room overrides, plugin version checks."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from app import __version__
from app.config import ROOM_ID_PATTERN, ROOM_KINDS
from app.database import Server
from app.matrix.mentions import (
    multiline_text_content,
)
from app.updates import ReleaseInfo, is_newer, parse_version
from app.updates.shell import plugin_jar_url

from ..core.shared import (
    LOGGER,
    ServerHealthState,
)


class ServerStartup:
    """hello handling: startup report, room overrides, plugin version checks."""

    async def _handle_server_startup(
        self, server_id: str, payload: dict[str, Any]
    ) -> None:
        """A fresh server boot: replace the generic "connection restored"
        notice with a startup report."""
        server = self.database.get_server(server_id)
        state = self.server_health.setdefault(
            server_id, ServerHealthState(connected=True)
        )
        outage_started = state.outage_started_at
        state.connected = True
        state.generation += 1
        self._cancel_health_task(state)
        state.offline_notice_sent = False
        state.planned_shutdown = False
        state.outage_started_at = None
        state.last_notice_at = time.monotonic()
        if (
            not self.settings.notify_server_start
            or self.shutting_down
            or server is None
            or not server.enabled
            or server.relay_group != self.context.relay_group
        ):
            return
        # The update check may take seconds; never stall this server's
        # message loop on it.
        task = asyncio.create_task(
            self._send_startup_report(server, payload, outage_started),
            name=f"startup-report-{server_id}",
        )
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)

    async def _send_startup_report(
        self, server: Server, payload: dict[str, Any], outage_started: float | None
    ) -> None:
        try:
            text = await self._startup_report(server, payload, outage_started)
            await self._send_room_content(
                multiline_text_content(text),
                use_command_thread=False,
                room_id=self._room_for(server.server_id, "server_status"),
            )
        except Exception:
            LOGGER.exception("发送服务器 %s 开服报告失败", server.server_id)

    def _warn_if_plugin_outdated(
        self, server_id: str, release: ReleaseInfo, *, once: bool
    ) -> None:
        version = str(self.server_hello.get(server_id, {}).get("pluginVersion", ""))
        if not is_newer(release.tag, version):
            return
        if once:
            if (server_id, release.tag) in self.update_notified:
                return
            self.update_notified.add((server_id, release.tag))
        LOGGER.warning(
            "服务器 %s 的桥接插件 %s 不是最新版本（最新 %s）。请下载 %s 替换该服务器 "
            "plugins/ 目录里的旧 jar，然后重启 Minecraft 服务器。",
            server_id, version, release.tag, plugin_jar_url(release),
        )

    async def _report_plugin_version(self, server_id: str) -> None:
        """Checks a newly connected server's plugin against GitHub."""
        release = await self.context.update_checker.latest()
        if release is not None and server_id in self.servers:
            self._warn_if_plugin_outdated(server_id, release, once=False)

    def server_version_lines(self) -> list[str]:
        """Connected servers with their plugin versions, for the console."""
        release = self.context.update_checker.cached
        lines = []
        for server_id in sorted(self.servers):
            version = str(self.server_hello.get(server_id, {}).get("pluginVersion", "")) or "未知"
            if release is None or parse_version(version) is None:
                state = ""
            elif is_newer(release.tag, version):
                state = f"（可更新到 {release.tag}）"
            else:
                state = "（最新）"
            lines.append(f"  {server_id}：插件 {version}{state}")
        return lines

    async def _startup_report(
        self, server: Server, payload: dict[str, Any], outage_started: float | None
    ) -> str:
        def text(key: str, default: str = "未知") -> str:
            value = payload.get(key)
            return str(value).strip()[:200] if value not in (None, "") else default

        plugin_version = text("pluginVersion")
        lines = [
            "✅ Minecraft 服务器已启动",
            f"服务器：{server.display_name} ({server.server_id})",
            f"服务端：{text('serverSoftware')} {text('minecraftVersion', '')}".rstrip(),
        ]
        if payload.get("serverVersion"):
            lines.append(f"核心版本：{text('serverVersion')}")
        plugin_line = f"桥接插件：{plugin_version}"
        if self.settings.update_check_enabled:
            plugin_line += f"（{await self.context.update_checker.describe(plugin_version)}）"
        lines.append(plugin_line)
        status = payload.get("pluginStatus")
        if isinstance(status, dict):
            papi = status.get("placeholderApi")
            if isinstance(papi, str):
                lines.append(f"PlaceholderAPI：{papi}")
            plugin_count = status.get("pluginCount")
            if isinstance(plugin_count, int):
                lines.append(f"已加载插件：{plugin_count} 个")
        backend_line = f"机器人后台：{__version__}"
        if self.settings.update_check_enabled:
            backend_line += f"（{await self.context.update_checker.describe(__version__)}）"
        lines.append(backend_line)
        if outage_started is not None:
            downtime = max(0, int(time.monotonic() - outage_started))
            lines.append(f"停机时长：约 {self._format_duration(downtime)}")
        return "\n".join(lines)

    async def _apply_room_overrides(
        self, server_id: str, payload: dict[str, Any]
    ) -> None:
        raw = dict(payload.get("rooms") or {}) if isinstance(payload.get("rooms"), dict) else {}
        if str(payload.get("settingsSource", "")).lower() == "backend":
            # The plugin follows plugin_settings: rooms set there win over its file.
            pushed = self.plugin_settings_for(server_id).get("rooms") or {}
            for key, value in pushed.items():
                raw[str(key).replace("-", "_")] = value
        overrides: dict[str, str] = {}
        if raw and getattr(self.context, "matrix_connected", True) is False:
            # shell 2.12.0-beta.23+: Matrix not connected yet; applied again once it is
            raw = {}
        if raw:
            for kind in ROOM_KINDS:
                value = raw.get(kind)
                if not isinstance(value, str) or not value.strip():
                    continue
                value = value.strip()
                if not ROOM_ID_PATTERN.fullmatch(value):
                    LOGGER.warning("服务器 %s 的 rooms.%s 不是有效房间 ID 或别名", server_id, kind)
                    continue
                room_id = await self.context.ensure_room(value)
                if room_id is not None:
                    overrides[kind] = room_id
                else:
                    LOGGER.warning(
                        "服务器 %s 的 rooms.%s=%s 不可用，改用默认房间", server_id, kind, value
                    )
        self.server_rooms[server_id] = overrides

    async def _plugin_version_loop(self) -> None:
        """Reports outdated plugins once per release (backend updates are
        reported by the shell)."""
        while True:
            release = await self.context.update_checker.latest()
            if release is not None:
                for server_id in list(self.servers):
                    self._warn_if_plugin_outdated(server_id, release, once=True)
            await asyncio.sleep(self.context.update_checker.interval_seconds)
