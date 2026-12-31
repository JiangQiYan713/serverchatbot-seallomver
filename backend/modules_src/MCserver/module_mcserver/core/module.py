"""MinecraftModule: state and lifecycle; behaviour comes from the mixins imported below."""
from __future__ import annotations

import asyncio
from typing import Any

from websockets.asyncio.server import ServerConnection

from app import __version__
from app.config import Settings
from app.database import Database
from app.modapi import BridgeModule, ModuleContext, ThreadTarget
from app.network import RouteSessions

from ..avatars.manager import AvatarManager
from ..binding.binding import Bindings
from ..bridge.events import PlayerEvents
from ..bridge.inbound import MatrixInbound
from ..bridge.policy import PluginServices
from ..bridge.groups import RelayGroups
from ..bridge.proxy import ProxyNetwork
from ..bridge.relay import ChatRelay
from ..commands.avatar import AvatarCommands
from ..commands.console import ServerConsole
from ..commands.matrix import MatrixCommands
from ..commands.online import OnlineCommands
from ..commands.ping import PingCommand
from ..commands.servers import ServerCommands
from ..connection.health import ServerHealth
from ..connection.startup import ServerStartup
from ..connection.websocket import PluginConnection
from ..guard.reconnect import ReconnectGuard
from .api import MinecraftAPI
from .shared import (
    LOGGER,
    MATRIX_COMMAND_ALIASES,
    MATRIX_COMMANDS,
    BindToken,
    InGameCommand,
    PendingOnlineBoard,
    PingSample,
    ReconnectActivity,
    ServerHealthState,
)


class MinecraftModule(ServerConsole, RelayGroups, ProxyNetwork, PluginConnection, ServerHealth, ServerStartup, PlayerEvents, ChatRelay, MatrixInbound, PluginServices, Bindings, ReconnectGuard, MatrixCommands, OnlineCommands, ServerCommands, PingCommand, AvatarCommands, BridgeModule):
    def __init__(self, context: ModuleContext, settings: Settings, database: Database):
        super().__init__(context)
        self.settings = settings
        self.database = database
        self.servers: dict[str, ServerConnection] = {}
        self.connection_token_hashes: dict[str, str] = {}
        self.bind_tokens: dict[str, BindToken] = {}
        self.reminder_times: dict[str, float] = {}
        self.online_query_threads: dict[str, tuple[ThreadTarget, float]] = {}
        self.ping_queries: dict[str, tuple[str, float, asyncio.Future[PingSample]]] = {}
        self.expired_ping_queries: dict[str, float] = {}
        self.board_queries: dict[str, tuple[PendingOnlineBoard, str]] = {}
        self.expired_board_queries: dict[str, float] = {}
        self.board_last_request: dict[str, float] = {}
        self.ingame_commands: dict[str, InGameCommand] = {}
        # message type prefix (e.g. "social_") → async callback(server_id, type, payload), 1.5.0+
        self.event_listeners: dict[str, Any] = {}
        self.plugin_requests: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        saved_avatar_mode = self.database.get_setting("avatar_display_mode")
        self.avatar_display_mode = (
            saved_avatar_mode
            if saved_avatar_mode in {"text", "emote"}
            else settings.avatar_display_mode
        )
        self.avatar_mode_lock = asyncio.Lock()
        self.reconnect_activity: dict[tuple[str, str], ReconnectActivity] = {}
        self.reconnect_guard_task: asyncio.Task[None] | None = None
        self.server_health: dict[str, ServerHealthState] = {}
        # Per-server room overrides announced by each plugin in its hello.
        self.server_rooms: dict[str, dict[str, str]] = {}
        self.server_hello: dict[str, dict[str, Any]] = {}
        # BungeeCord proxies (1.7.0): proxy id → its sub-servers as last reported, and when
        self.proxy_servers: dict[str, list[dict[str, Any]]] = {}
        self.proxy_updated: dict[str, float] = {}
        self.background_tasks: set[asyncio.Task[None]] = set()
        self.config_rooms: dict[str, str] = {}
        self.update_notified: set[tuple[str, str]] = set()
        from app.util.schedule import QuietWindows, resolve_timezone

        self.quiet_windows = QuietWindows.parse(settings.server_health_quiet_windows)
        self.timezone = resolve_timezone(settings.timezone)
        self.avatar_manager = AvatarManager(
            self.database,
            context.matrix_client,
            settings.avatar_directory,
            settings.avatar_lookup_timeout_seconds,
            sessions=RouteSessions(
                context.route_monitor,
                timeout_seconds=settings.avatar_lookup_timeout_seconds,
                user_agent=f"MatrixChatBridge/{__version__}",
            ),
        )
        self.api = MinecraftAPI(self)
        self.plugin_setting_warnings: set[tuple[str, str]] = set()
        context.provide("minecraft", self.api)
        context.websocket("/minecraft", self._websocket_handler)
        context.console_command("server", self._server_console,
                                "server list|create|modify|remove  登记 / 查看 / 改名、换 token / 删除服务器")
        for name in MATRIX_COMMANDS:
            context.command(name, self._on_command, aliases=MATRIX_COMMAND_ALIASES.get(name, ()))
        context.on_message(self._on_room_text)
        context.on_media(self._on_room_media)

    @property
    def matrix_client(self) -> Any:
        return self.context.matrix_client

    @property
    def main_room_id(self) -> str:
        return self.context.main_room_id

    @property
    def command_thread(self):
        return self.context.command_thread

    @property
    def shutting_down(self) -> bool:
        return self.context.shutting_down

    async def start(self) -> None:
        # The avatar manager was created before login; give it the live client.
        self.avatar_manager.matrix_client = self.context.matrix_client
        if self.settings.update_check_enabled:
            self._spawn(self._plugin_version_loop())
        if hasattr(self.context, "wait_matrix"):
            # shell 2.12.0-beta.23+: modules start before Matrix is connected (and keep running
            # while it is retried); the Matrix side waits for the connection.
            self._spawn(self._start_matrix_side())
        else:
            await self._join_event_rooms()
            if self._avatar_emotes_enabled():
                await self.avatar_manager.start()
        if self.settings.reconnect_guard_enabled:
            self.database.expire_reconnect_mutes(self.settings.reconnect_guard_quiet_seconds)
            self.reconnect_guard_task = asyncio.create_task(
                self._reconnect_guard_cleanup_loop(), name="reconnect-guard-cleanup"
            )

    async def stop(self) -> None:
        for state in self.server_health.values():
            if state.pending_task is not None:
                state.pending_task.cancel()
        await asyncio.gather(
            *(s.pending_task for s in self.server_health.values() if s.pending_task is not None),
            return_exceptions=True,
        )
        if self.reconnect_guard_task is not None:
            self.reconnect_guard_task.cancel()
            await asyncio.gather(self.reconnect_guard_task, return_exceptions=True)
        await self.avatar_manager.close()
        background = list(self.background_tasks)
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        for websocket in list(self.servers.values()):
            try:
                await websocket.close(code=1012, reason="Bot restarting")
            except Exception:
                pass
        self.servers.clear()
        self.database.close()

    async def _start_matrix_side(self) -> None:
        """Event rooms, the plugins' own room settings and player avatars, once Matrix is connected."""
        await self.context.wait_matrix()
        await self._join_event_rooms()
        for server_id, payload in list(self.server_hello.items()):
            if server_id in self.servers:
                try:
                    await self._apply_room_overrides(server_id, payload)
                except Exception:
                    LOGGER.exception("服务器 %s 的房间设置应用失败", server_id)
        if self._avatar_emotes_enabled():
            await self.avatar_manager.start()

    async def _join_event_rooms(self) -> None:
        for kind, reference in self.settings.rooms.items():
            room_id = await self.context.ensure_room(reference)
            if room_id is None:
                LOGGER.warning("rooms.%s=%s 不可用，改用主房间", kind, reference)
            else:
                self.config_rooms[kind] = room_id

    def _spawn(self, coroutine: Any) -> None:
        task = asyncio.create_task(coroutine)
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)

    async def _send_user_notice(
        self,
        matrix_id: str,
        text: str,
        thread_root_event_id: str | None = None,
        use_command_thread: bool = True,
    ) -> None:
        await self.context.send_user_notice(
            matrix_id,
            text,
            thread_root_event_id=thread_root_event_id,
            use_command_thread=use_command_thread,
        )

    async def _send_room_content(
        self,
        content: dict[str, object],
        transaction_id: str | None = None,
        thread_root_event_id: str | None = None,
        reply_to_event_id: str | None = None,
        use_command_thread: bool = True,
        room_id: str | None = None,
    ) -> None:
        await self.context.send_room_content(
            content,
            transaction_id=transaction_id,
            thread_root_event_id=thread_root_event_id,
            reply_to_event_id=reply_to_event_id,
            use_command_thread=use_command_thread,
            room_id=room_id,
        )

    def status_lines(self) -> list[str]:
        connected = sorted(self.servers)
        lines = [
            f"Minecraft：已连接服务器 {len(connected)} 台："
            + (", ".join(connected) if connected else "无")
        ]
        lines.extend(self.server_version_lines())
        return lines
