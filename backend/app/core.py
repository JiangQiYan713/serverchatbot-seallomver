"""The backend shell: Matrix login and sync, admins, the listen port, network
routes, update checks and the module host.

The shell knows nothing about Minecraft; that lives in module_MCserver.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import re
import shutil
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

from nio import (
    AsyncClient,
    LoginResponse,
    MatrixRoom,
    RoomMessageAudio,
    RoomMessageFile,
    RoomMessageImage,
    RoomMessageText,
    RoomMessageVideo,
    RoomSendResponse,
    StickerEvent,
    SyncResponse,
    WhoamiResponse,
)
from websockets.asyncio.server import ServerConnection, serve

from . import __version__
from .config import Settings, load_yaml
from .configupdate import update_module_config
from .database import Database
from .layout import Layout
from .mentions import user_notice_content
from .modapi import (
    BridgeModule,
    CommandRequest,
    CommandSpec,
    ConsoleCommandSpec,
    ModuleContext,
    ModuleError,
    ThreadTarget,
)
from .modloader import ModuleSource, discover, forget_paths, import_package
from .modupdate import ModuleUpdater
from .network import RouteMonitor, RouteSessions
from .updates import UpdateChecker, is_newer

LOGGER = logging.getLogger("matrix_bridge")
MATRIX_ID_PATTERN = re.compile(r"@[^\s:]+:\S+")
COMMAND_PREFIXES = frozenset({"!", "#"})
# Matrix commands owned by the shell ("console" commands).
SHELL_COMMANDS = frozenset({"help", "帮助", "admin", "module"})
# First words of the backend console commands owned by the shell.
SHELL_CONSOLE_WORDS = frozenset({
    "stop", "end", "exit", "quit", "status", "vpnlist", "update", "reload",
    "migrate", "module", "help",
})
MEDIA_LABELS = {
    RoomMessageImage: "[图片]",
    RoomMessageVideo: "[视频]",
    RoomMessageAudio: "[语音]",
    RoomMessageFile: "[文件]",
    StickerEvent: "[贴纸]",
}


def parse_command(text: str) -> tuple[str, str] | None:
    """``#list foo`` -> ("list", "foo"); None when not a command."""
    if len(text) < 2 or text[0] not in COMMAND_PREFIXES or text[1].isspace():
        return None
    parts = text[1:].split(maxsplit=1)
    return parts[0].casefold(), (parts[1] if len(parts) > 1 else "")


@dataclass(slots=True)
class LoadedModule:
    source: ModuleSource
    context: ModuleContext
    instance: BridgeModule | None = None
    state: str = "loaded"          # loaded / running / failed
    error: str = ""
    commands: list[str] = field(default_factory=list)


class BotCore:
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
        self.modules: list[LoadedModule] = []
        self.module_problems: list[str] = []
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

    # ------------------------------------------------------------------ modules

    def load_modules(self) -> None:
        """Imports every module and collects what it registers. A module
        whose commands clash with the shell or an earlier module is refused
        as a whole, so nothing is half-registered."""
        sources, problems = discover(self.layout.module_dir)
        self.module_problems = list(problems)
        for problem in problems:
            LOGGER.error("模块未加载：%s", problem)
        for source in sources:
            try:
                context = self._module_context(source)
                package = import_package(source)
                setup = getattr(package, "setup", None)
                if not callable(setup):
                    raise ModuleError(f"{source.package} 没有 setup(context) 函数")
                instance = setup(context)
                if not isinstance(instance, BridgeModule):
                    raise ModuleError("setup(context) 必须返回 BridgeModule")
                conflicts = self._conflicts(context)
                if conflicts:
                    raise ModuleError("命令冲突，整个模块未加载：" + "；".join(conflicts))
            except ModuleError as error:
                self._module_failed(source, str(error))
                continue
            except Exception as error:
                LOGGER.exception("模块 %s 初始化失败", source.label)
                self._module_failed(source, f"{type(error).__name__}: {error}")
                continue
            loaded = LoadedModule(source, context, instance)
            self._commit(loaded)
            self.modules.append(loaded)
            LOGGER.info(
                "已加载模块 %s（%s）%s",
                source.label,
                source.origin.name,
                f"：{source.description}" if source.description else "",
            )
        if not self.modules:
            LOGGER.warning(
                "module 目录中没有可用模块，机器人只作为外壳运行（登录、房间、管理员、线路检测）。"
                "输入 module check 查看可安装的模块，module install <模块名> 安装（如 module install MCserver）。"
            )

    def _module_failed(self, source: ModuleSource, error: str) -> None:
        message = f"{source.origin.name}（{source.label}）：{error}"
        self.module_problems.append(message)
        LOGGER.error("模块未加载：%s", message)

    def _module_context(self, source: ModuleSource) -> ModuleContext:
        name = source.name
        data_dir = self.layout.module_data(name)
        config: dict[str, Any] = {}
        config_path = None
        if not self.layout.split and source.manifest.get("legacy_config") == "shell":
            # 0.x layout: this module's settings are in the single config.yml.
            config_path = self.layout.legacy_config if self.layout.legacy_config.is_file() else None
        else:
            config_path = self.layout.module_config(name)
            example_name = str(source.manifest.get("config_example", "") or "")
            example = source.root / example_name if example_name else None
            if not config_path.is_file() and example is not None and example.is_file():
                if self.layout.split:
                    config_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(example, config_path)
                    LOGGER.info("已为模块 %s 创建默认配置 %s", name, config_path)
                else:
                    config_path = example  # read-only defaults until migration
            elif (
                self.layout.split
                and config_path.is_file()
                and example is not None
                and example.is_file()
            ):
                try:
                    update_module_config(config_path, example, self.layout.data_and_config)
                except Exception as error:
                    LOGGER.error("模块 %s 的配置自动升级失败，继续使用原配置：%s", name, error)
            if not config_path.is_file():
                config_path = None
        if config_path is not None:
            config = load_yaml(config_path)
        return ModuleContext(
            self, name, source.version, config, config_path, data_dir, source.manifest
        )

    def _conflicts(self, context: ModuleContext) -> list[str]:
        problems: list[str] = []
        seen: set[str] = set()
        for spec in context.registrations.commands:
            for name in spec.names():
                if not name or any(char.isspace() for char in name):
                    problems.append(f"命令名 {name!r} 无效")
                elif name in SHELL_COMMANDS:
                    problems.append(f"#{name} 是外壳命令")
                elif name in self.commands:
                    problems.append(f"#{name} 已由模块 {self.commands[name].module} 注册")
                elif name in seen:
                    problems.append(f"#{name} 在本模块中重复注册")
                seen.add(name)
        seen_console: set[str] = set()
        for spec in context.registrations.console_commands:
            first = spec.name.split(" ", 1)[0] if spec.name else ""
            if not first:
                problems.append("控制台命令名不能为空")
            elif first in SHELL_CONSOLE_WORDS:
                problems.append(f"控制台命令 {spec.name} 与外壳命令 {first} 冲突")
            elif spec.name in self.console_commands:
                problems.append(
                    f"控制台命令 {spec.name} 已由模块 {self.console_commands[spec.name].module} 注册"
                )
            elif spec.name in seen_console:
                problems.append(f"控制台命令 {spec.name} 在本模块中重复注册")
            seen_console.add(spec.name)
        for path in context.registrations.websockets:
            if path in self.ws_routes:
                problems.append(f"WebSocket 路径 {path} 已被其他模块占用")
        for service in context.registrations.services:
            if service in self.services:
                problems.append(f"共享服务名 {service} 已被其他模块占用")
        return problems

    def _commit(self, loaded: LoadedModule) -> None:
        registrations = loaded.context.registrations
        for spec in registrations.commands:
            for name in spec.names():
                self.commands[name] = spec
            loaded.commands.append(spec.name)
        for spec in registrations.console_commands:
            self.console_commands[spec.name] = spec
        self.ws_routes.update(registrations.websockets)
        self.message_hooks.extend(registrations.message_hooks)
        self.media_hooks.extend(registrations.media_hooks)
        self.services.update(registrations.services)

    def _withdraw(self, loaded: LoadedModule) -> None:
        registrations = loaded.context.registrations
        for spec in registrations.commands:
            for name in spec.names():
                if self.commands.get(name) is spec:
                    del self.commands[name]
        for spec in registrations.console_commands:
            if self.console_commands.get(spec.name) is spec:
                del self.console_commands[spec.name]
        for path, handler in registrations.websockets.items():
            if self.ws_routes.get(path) is handler:
                del self.ws_routes[path]
        self.message_hooks = [h for h in self.message_hooks if h not in registrations.message_hooks]
        self.media_hooks = [h for h in self.media_hooks if h not in registrations.media_hooks]
        for service, value in registrations.services.items():
            if self.services.get(service) is value:
                del self.services[service]

    async def _start_modules(self) -> None:
        for loaded in self.modules:
            if loaded.instance is None:
                continue
            try:
                await loaded.instance.start()
                loaded.state = "running"
            except Exception as error:
                LOGGER.exception("模块 %s 启动失败，已停用", loaded.source.label)
                loaded.state = "failed"
                loaded.error = f"{type(error).__name__}: {error}"
                self._withdraw(loaded)

    async def _stop_modules(self) -> None:
        for loaded in reversed(self.modules):
            if loaded.instance is None or loaded.state != "running":
                continue
            try:
                await loaded.instance.stop()
            except Exception:
                LOGGER.exception("模块 %s 停止时出错", loaded.source.label)
            loaded.state = "stopped"
        forget_paths([loaded.source for loaded in self.modules])

    # --------------------------------------------------------------------- run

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
            await self._authenticate_matrix()
            if self.settings.update_check_enabled:
                self.spawn(self._update_watch_loop())
            if self.settings.module_update_check_enabled:
                self.spawn(self._module_update_loop())
            sync_token = await self._prepare_sync()
            await self._join_main_room()
            self._register_callbacks()
            await self._start_modules()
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
                    await self._sync_forever(sync_token)
            else:
                LOGGER.info("没有模块注册 WebSocket 路径，不开启监听端口。")
                await self._sync_forever(sync_token)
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

    async def _update_watch_loop(self) -> None:
        """Re-checks GitHub every update_check.interval_hours."""
        while True:
            release = await self.update_checker.latest()
            if (
                release is not None
                and is_newer(release.tag, __version__)
                and release.tag not in self.update_notified
            ):
                self.update_notified.add(release.tag)
                LOGGER.warning(
                    "机器人后台有新版本 %s（当前 %s）：输入 update check 查看，"
                    "update confirm 自动更新并重启。",
                    release.tag, __version__,
                )
            await asyncio.sleep(self.update_checker.interval_seconds)

    async def _module_update_loop(self) -> None:
        """Checks the module releases every module_updates.interval."""
        await asyncio.sleep(30)  # let the route scan and login settle first
        while True:
            try:
                result = await self.module_updater.check()
            except Exception as error:  # network trouble must never break anything
                LOGGER.warning("检查模块更新失败：%s", error or type(error).__name__)
            else:
                fresh = [
                    name for name in result.updatable
                    if name not in self.module_updater.notified
                ]
                if fresh:
                    self.module_updater.notified.update(fresh)
                    LOGGER.warning(
                        "模块有新版本：%s。输入 module check 查看，module update all 一键更新。",
                        "、".join(fresh),
                    )
            await asyncio.sleep(self.settings.module_update_interval_seconds)

    # ------------------------------------------------------------------ matrix

    async def _authenticate_matrix(self) -> None:
        saved_token = self.database.get_setting("matrix_access_token")
        saved_device = self.database.get_setting("matrix_device_id")
        if saved_token:
            self.matrix_client.access_token = saved_token
            self.matrix_client.user_id = self.settings.matrix_id
            self.matrix_client.device_id = saved_device or ""
            whoami = await self.matrix_client.whoami()
            if isinstance(whoami, WhoamiResponse) and whoami.user_id == self.settings.matrix_id:
                LOGGER.info("已恢复 Matrix 登录会话，设备 ID: %s", saved_device or "unknown")
                return
            LOGGER.warning("保存的 Matrix access token 已失效，将重新登录")
            self.database.delete_setting("matrix_access_token")
            self.database.delete_setting("matrix_device_id")
            self.matrix_client.access_token = ""

        if not self.settings.matrix_password:
            raise RuntimeError("Matrix 密码未配置，且没有可恢复的登录会话")
        response = await self.matrix_client.login(
            self.settings.matrix_password,
            device_name="Minecraft Matrix Bridge",
        )
        if not isinstance(response, LoginResponse):
            raise RuntimeError(f"Matrix 登录失败: {response}")
        self.database.set_setting("matrix_access_token", response.access_token)
        self.database.set_setting("matrix_device_id", response.device_id)
        LOGGER.info("Matrix 登录成功，设备 ID: %s", response.device_id)

    async def _join_main_room(self) -> None:
        main = await self.ensure_room(self.settings.room_id)
        if main is None:
            if self.settings.room_id.startswith("#"):
                raise RuntimeError(
                    f"无法解析主房间别名 {self.settings.room_id}；请确认别名存在且已邀请机器人"
                )
            LOGGER.warning("无法加入主房间 %s，请确认已邀请机器人", self.settings.room_id)
        else:
            self.main_room_id = main

    async def ensure_room(self, reference: str) -> str | None:
        """Resolves an alias (#name:server) or ID (!id:server) to a joined
        room ID, joining it if needed. Returns None when that fails."""
        cached = self.room_references.get(reference)
        if cached is not None:
            return cached
        joined = getattr(self.matrix_client, "rooms", {})
        room_id = reference if reference.startswith("!") else None
        if reference.startswith("#"):
            try:
                response = await self.matrix_client.room_resolve_alias(reference)
            except Exception as error:
                LOGGER.warning("解析房间别名 %s 失败: %s", reference, error)
                response = None
            resolved = getattr(response, "room_id", None)
            if isinstance(resolved, str) and resolved.startswith("!"):
                room_id = resolved
                LOGGER.info("房间别名 %s → %s", reference, resolved)
        if room_id is not None and room_id in joined:
            self.room_references[reference] = room_id
            return room_id
        try:
            # Joining by alias also works for rooms we were not invited to
            # but which allow joining.
            response = await self.matrix_client.join(reference)
        except Exception as error:
            LOGGER.warning("加入房间 %s 失败: %s", reference, error)
            return None
        joined_id = getattr(response, "room_id", None)
        if isinstance(joined_id, str) and joined_id.startswith("!"):
            LOGGER.info("已加入房间 %s (%s)", reference, joined_id)
            self.room_references[reference] = joined_id
            return joined_id
        LOGGER.warning("加入房间 %s 失败（请先邀请机器人）: %s", reference, response)
        return None

    async def _prepare_sync(self) -> str | None:
        saved_token = self.database.get_setting("matrix_sync_token")
        if saved_token:
            return saved_token
        # Bootstrap room state without replaying old timeline messages.
        response = await self.matrix_client.sync(timeout=0, full_state=True)
        if not isinstance(response, SyncResponse):
            raise RuntimeError(f"Matrix 初始同步失败: {response}")
        self.database.set_setting("matrix_sync_token", response.next_batch)
        LOGGER.info("首次同步完成；已有历史消息不会被重新转发")
        return response.next_batch

    def _register_callbacks(self) -> None:
        self.matrix_client.add_event_callback(self._on_matrix_text, RoomMessageText)
        for event_type in MEDIA_LABELS:
            self.matrix_client.add_event_callback(self._on_matrix_media, event_type)
        self.matrix_client.add_response_callback(self._on_sync_response, SyncResponse)

    async def _on_sync_response(self, response: SyncResponse) -> None:
        self.database.set_setting("matrix_sync_token", response.next_batch)

    def _accept_matrix_event(self, room: MatrixRoom, event: Any) -> bool:
        return (
            room.room_id == self.main_room_id
            and event.sender != self.settings.matrix_id
            and bool(getattr(event, "event_id", ""))
            and not self.database.is_processed("matrix", event.event_id)
        )

    async def _on_matrix_text(self, room: MatrixRoom, event: RoomMessageText) -> None:
        if not self._accept_matrix_event(room, event):
            return
        thread_token: Token[ThreadTarget | None] | None = None
        try:
            text = event.body.strip()
            if not text:
                return
            parsed = parse_command(text)
            command, args = parsed if parsed is not None else ("", "")
            spec = self.commands.get(command) if command else None
            if command in SHELL_COMMANDS or spec is not None:
                thread_token = self.command_thread.set(self._thread_target_for_command(event))
                if command in {"help", "帮助"}:
                    await self._send_command_help(room, event.sender)
                elif command == "admin":
                    await self._handle_admin_command(room, event, text)
                elif command == "module":
                    await self._handle_module_command(room, event.sender)
                else:
                    await spec.handler(CommandRequest(
                        room, event, event.sender, text, command, args
                    ))
            else:
                for hook in list(self.message_hooks):
                    try:
                        await hook(room, event, text)
                    except Exception:
                        LOGGER.exception("模块处理 Matrix 消息失败: %s", event.event_id)
        except Exception:
            LOGGER.exception("处理 Matrix 文本事件失败: %s", event.event_id)
            return
        finally:
            if thread_token is not None:
                self.command_thread.reset(thread_token)
        self.database.mark_processed("matrix", event.event_id)

    async def _on_matrix_media(self, room: MatrixRoom, event: Any) -> None:
        if not self._accept_matrix_event(room, event):
            return
        label = next(
            (name for event_type, name in MEDIA_LABELS.items() if isinstance(event, event_type)),
            "[媒体]",
        )
        for hook in list(self.media_hooks):
            try:
                await hook(room, event, label)
            except Exception:
                LOGGER.exception("模块处理 Matrix 媒体事件失败: %s", event.event_id)
        self.database.mark_processed("matrix", event.event_id)

    # ---------------------------------------------------------------- commands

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

    def module_summary_lines(self) -> list[str]:
        lines = [f"🧩 已加载模块（后台 {__version__}）"]
        if not self.modules:
            lines.append("• 无（仅外壳）")
        for loaded in self.modules:
            state = {"running": "运行中", "failed": "启动失败", "loaded": "未启动", "stopped": "已停止"}.get(
                loaded.state, loaded.state
            )
            commands = "、".join(f"#{name}" for name in loaded.commands) or "无"
            line = f"• {loaded.source.label}（{state}）命令：{commands}"
            if loaded.error:
                line += f"；错误：{loaded.error}"
            lines.append(line)
        for problem in self.module_problems:
            lines.append(f"• 未加载：{problem}")
        return lines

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

    # ------------------------------------------------------------------ output

    async def send_user_notice(
        self,
        matrix_id: str,
        text: str,
        thread_root_event_id: str | None = None,
        use_command_thread: bool = True,
    ) -> None:
        await self.send_room_content(
            user_notice_content(matrix_id, text),
            thread_root_event_id=thread_root_event_id,
            use_command_thread=use_command_thread,
        )

    async def send_room_content(
        self,
        content: dict[str, object],
        transaction_id: str | None = None,
        thread_root_event_id: str | None = None,
        reply_to_event_id: str | None = None,
        use_command_thread: bool = True,
        room_id: str | None = None,
    ) -> None:
        target = self.command_thread.get() if use_command_thread else None
        root_event_id = thread_root_event_id or (
            target.root_event_id if target is not None else None
        )
        reply_event_id = reply_to_event_id or (
            target.reply_to_event_id if target is not None else root_event_id
        )
        if root_event_id:
            content = dict(content)
            content["m.relates_to"] = {
                "rel_type": "m.thread",
                "event_id": root_event_id,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": reply_event_id or root_event_id},
            }
        response = await self.matrix_client.room_send(
            room_id=room_id or self.main_room_id,
            message_type="m.room.message",
            content=content,
            tx_id=transaction_id,
        )
        if not isinstance(response, RoomSendResponse):
            raise RuntimeError(f"Matrix 发送失败: {response}")

    @staticmethod
    def _thread_target_for_command(event: Any) -> ThreadTarget:
        source = getattr(event, "source", {})
        content = source.get("content", {}) if isinstance(source, dict) else {}
        relation = content.get("m.relates_to", {}) if isinstance(content, dict) else {}
        existing_root = (
            relation.get("event_id")
            if isinstance(relation, dict) and relation.get("rel_type") == "m.thread"
            else None
        )
        return ThreadTarget(
            root_event_id=existing_root if isinstance(existing_root, str) else event.event_id,
            reply_to_event_id=event.event_id,
        )

    # ----------------------------------------------------------------- console

    def status_lines(self) -> list[str]:
        lines = [f"后台 {__version__}；{self.layout.describe()}"]
        running = [m for m in self.modules if m.state == "running"]
        lines.append(
            f"模块 {len(running)}/{len(self.modules)} 运行中："
            + ("、".join(m.source.label for m in self.modules) or "无（仅外壳）")
        )
        for loaded in running:
            try:
                lines.extend(loaded.instance.status_lines())
            except Exception:
                LOGGER.exception("模块 %s 状态输出失败", loaded.source.name)
        return lines

    def console_help(self) -> list[str]:
        return [
            f"  {spec.name}  {spec.summary}（模块 {spec.module}）"
            for spec in sorted(self.console_commands.values(), key=lambda item: item.name)
        ]

    async def run_console_command(self, command: str) -> bool:
        """Runs a module console command; False when none matches."""
        spec = self.console_commands.get(command)
        args = ""
        if spec is None:
            for name in sorted(self.console_commands, key=len, reverse=True):
                if command.startswith(name + " "):
                    spec = self.console_commands[name]
                    args = command[len(name) + 1:]
                    break
        if spec is None:
            return False
        try:
            result = spec.handler(args)
            if inspect.isawaitable(result):
                await result
        except Exception:
            LOGGER.exception("控制台命令 %s 执行失败", spec.name)
        return True
