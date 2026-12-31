"""BotCore: owns the Matrix client, routes, update checkers and the loaded modules; behaviour is split into the mixins imported below."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import Any

from nio import (
    AsyncClient,
)
from websockets.asyncio.server import ServerConnection, serve

from .. import __version__
from ..config import Settings
from ..database import Database
from ..modapi import (
    CommandSpec,
    ConsoleCommandSpec,
    ThreadTarget,
)
from ..network import RouteMonitor, RouteSessions
from ..updates import UpdateChecker
from ..updates.modules import ModuleUpdater
from .admin import ShellCommands
from .commands import LOGGER
from .console import ConsoleBridge
from .host import LoadedModule, ModuleHost
from .layout import Layout
from .matrixlink import MatrixLink
from .messages import MatrixMessages
from .rooms import MatrixSession
from .watch import UpdateWatch


class BotCore(ModuleHost, UpdateWatch, MatrixLink, MatrixSession, MatrixMessages, ShellCommands, ConsoleBridge):
    def __init__(
        self,
        settings: Settings,
        layout: Layout,
        database: Database | None = None,
        console_raw: dict[str, Any] | None = None,
    ):
        self.settings = settings
        self.layout = layout
        self.console_raw = console_raw or {}
        self.database = database or Database(self.console_database_path())
        self.matrix_client = AsyncClient(settings.matrix_url, settings.matrix_id)
        self.command_thread: ContextVar[ThreadTarget | None] = ContextVar(
            f"matrix_command_thread_{id(self)}", default=None
        )
        self.main_room_id = settings.room_id if settings.room_id.startswith("!") else ""
        self.room_references: dict[str, str] = {}
        self.background_tasks: set[asyncio.Task[Any]] = set()
        self.shutting_down = False
        self._init_matrix_link()
        self.modules: list[LoadedModule] = []
        self.module_problems: list[str] = []
        self.disabled_modules: list[dict[str, str]] = []
        self.commands: dict[str, CommandSpec] = {}
        self.console_commands: dict[str, ConsoleCommandSpec] = {}
        self.ws_routes: dict[str, Any] = {}
        self.message_hooks: list[Any] = []
        self.media_hooks: list[Any] = []
        self.services: dict[str, Any] = {}
        self.update_notified: set[str] = set()
        self.route_monitor: RouteMonitor | None = (
            RouteMonitor(
                settings.matrix_url,
                interval_seconds=settings.route_interval_seconds,
                probe_timeout_seconds=settings.route_probe_timeout_seconds,
                switch_margin_ms=settings.route_switch_margin_ms,
                include_direct=settings.route_include_direct,
                scan_host=settings.route_scan_host,
                ports=settings.route_ports,
                extra_proxies=settings.route_extra_proxies,
                log_each_scan=settings.route_log_each_scan,
                probe_targets=settings.route_probe_targets,
            )
            if settings.route_selection_enabled
            else None
        )
        # GitHub and other HTTP traffic follow the route picked for Matrix.
        self.http_routes = RouteSessions(
            self.route_monitor,
            timeout_seconds=120,
            user_agent=f"MatrixChatBridge/{__version__}",
        )
        self.update_checker = UpdateChecker(
            settings.update_repository,
            settings.update_include_prereleases,
            settings.update_check_interval_hours,
            sessions=self.http_routes,
        )
        self.module_updater = ModuleUpdater(
            settings.update_repository,
            settings.update_include_prereleases,
            self.http_routes,
            layout.module_dir,
            __version__,
        )

    def console_database_path(self):
        if self.layout.split:
            return self.layout.console_data / "bridge.db"
        return self.settings.database_path

    async def run(self) -> None:
        try:
            self.load_modules()
            if self.route_monitor is not None:
                # Pick the best route before logging in, then keep re-checking.
                self.route_monitor.attach(self.matrix_client)
                try:
                    await self.route_monitor.scan()
                except Exception:
                    LOGGER.exception("首次线路检测失败，使用直连")
                self.route_monitor.start()
            if self.settings.update_check_enabled:
                self.spawn(self._update_watch_loop())
            if self.settings.module_update_check_enabled:
                self.spawn(self._module_update_loop())
            # 2.12.0-beta.23: modules and the WebSocket port no longer wait for Matrix; the
            # connection is made (and retried after 1, 2, 4, 8 … minutes) in the background.
            await self._start_modules()
            matrix = self.spawn(self._matrix_loop())
            if self.ws_routes:
                LOGGER.info(
                    "监听 %s:%d，WebSocket 路径：%s",
                    self.settings.ws_host,
                    self.settings.ws_port,
                    "、".join(sorted(self.ws_routes)),
                )
                async with serve(
                    self._websocket_dispatch,
                    self.settings.ws_host,
                    self.settings.ws_port,
                    max_size=65_536,
                    max_queue=32,
                    ping_interval=20,
                    ping_timeout=20,
                ):
                    await matrix
            else:
                LOGGER.info("没有模块注册 WebSocket 路径，不开启监听端口。")
                await matrix
        finally:
            self.shutting_down = True
            await self._stop_modules()
            background = list(self.background_tasks)
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            if self.route_monitor is not None:
                await self.route_monitor.close()
            await self.http_routes.close()
            await self.matrix_client.close()
            self.database.close()

    async def _sync_forever(self, sync_token: str | None) -> None:
        await self.matrix_client.sync_forever(
            timeout=30_000,
            since=sync_token,
            full_state=True,
            set_presence="online",
        )

    async def _websocket_dispatch(self, websocket: ServerConnection) -> None:
        path = websocket.request.path.split("?", 1)[0]
        handler = self.ws_routes.get(path)
        if handler is None:
            await websocket.close(code=4004, reason="Not Found")
            return
        await handler(websocket)

    def spawn(self, coroutine: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coroutine)
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task
