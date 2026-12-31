"""Public interface between the backend shell and its modules.

A module is a zip (or folder) in ``module/`` containing ``module.yml`` and
one Python package. The shell imports the package and calls its
``setup(context)`` function, which returns a :class:`BridgeModule`.

Everything a module may use is on :class:`ModuleContext`; the rest of the
shell is internal and may change between versions. See ``module_demo.zip``
for a commented example.
"""
from __future__ import annotations

import asyncio
import logging
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:  # pragma: no cover
    from nio import AsyncClient, MatrixRoom

    from .config import Settings
    from .core.layout import Layout
    from .network import RouteMonitor, RouteSessions
    from .updates import UpdateChecker

# Bumped when a change would break existing modules.
API_VERSION = 1


class ModuleError(Exception):
    """A module could not be loaded; the message is shown to the operator."""


@dataclass(frozen=True, slots=True)
class ThreadTarget:
    root_event_id: str
    reply_to_event_id: str


@dataclass(slots=True)
class CommandRequest:
    """One Matrix room command such as ``#list`` or ``!game roll``."""

    room: "MatrixRoom"
    event: Any
    sender: str
    text: str          # the whole message, prefix included
    command: str       # the command word, lower case, without prefix
    args: str          # everything after the command word

    @property
    def argv(self) -> list[str]:
        """Arguments split like a shell; raises ValueError on bad quotes."""
        import shlex

        return shlex.split(self.args)


CommandHandler = Callable[[CommandRequest], Awaitable[None]]
ConsoleHandler = Callable[[str], Awaitable[None] | None]
MessageHook = Callable[["MatrixRoom", Any, str], Awaitable[None]]
WebSocketHandler = Callable[[Any], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class CommandSpec:
    name: str
    handler: CommandHandler
    aliases: tuple[str, ...] = ()
    module: str = ""

    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True, slots=True)
class ConsoleCommandSpec:
    name: str
    handler: ConsoleHandler
    summary: str = ""
    module: str = ""


@dataclass(slots=True)
class Registrations:
    """What a module asked for during ``setup``; committed only if it loads."""

    commands: list[CommandSpec] = field(default_factory=list)
    console_commands: list[ConsoleCommandSpec] = field(default_factory=list)
    websockets: dict[str, WebSocketHandler] = field(default_factory=dict)
    message_hooks: list[MessageHook] = field(default_factory=list)
    media_hooks: list[MessageHook] = field(default_factory=list)
    services: dict[str, Any] = field(default_factory=dict)


class BridgeModule:
    """Base class for modules. Override what you need."""

    def __init__(self, context: "ModuleContext"):
        self.context = context

    async def start(self) -> None:
        """Called after the bot has logged in and joined its rooms."""

    async def stop(self) -> None:
        """Called on stop, reload and update; close sockets and files here."""

    def help_lines(self, role: str | None) -> list[str]:
        """Lines for ``#help``. ``role`` is "owner", "admin" or None."""
        return []

    def status_lines(self) -> list[str]:
        """Lines for the console ``status`` command."""
        return []


class ModuleContext:
    """What the shell offers to one module."""

    def __init__(
        self,
        core: Any,
        name: str,
        version: str,
        config: dict[str, Any],
        config_path: Path | None,
        data_dir: Path,
        manifest: dict[str, Any],
    ):
        self._core = core
        self.name = name
        self.version = version
        self.config = config
        self.config_path = config_path
        self.data_dir = data_dir
        self.manifest = manifest
        self.logger = logging.getLogger(f"matrix_bridge.module.{name}")
        self.registrations = Registrations()

    # ------------------------------------------------------------ registration

    def command(
        self, name: str, handler: CommandHandler, *, aliases: tuple[str, ...] | list[str] = ()
    ) -> None:
        """Registers a Matrix command (``#name`` / ``!name``) in the main room."""
        self.registrations.commands.append(
            CommandSpec(name.casefold(), handler, tuple(a.casefold() for a in aliases), self.name)
        )

    def console_command(self, name: str, handler: ConsoleHandler, summary: str = "") -> None:
        """Registers a backend console command; ``handler(args)`` may be async."""
        self.registrations.console_commands.append(
            ConsoleCommandSpec(" ".join(name.casefold().split()), handler, summary, self.name)
        )

    def websocket(self, path: str, handler: WebSocketHandler) -> None:
        """Serves WebSocket connections on ``ws://<listen>/<path>``."""
        if not path.startswith("/"):
            path = "/" + path
        self.registrations.websockets[path] = handler

    def on_message(self, hook: MessageHook) -> None:
        """Ordinary (non-command) text in the main room: ``hook(room, event, text)``."""
        self.registrations.message_hooks.append(hook)

    def on_media(self, hook: MessageHook) -> None:
        """Images, files, stickers… in the main room: ``hook(room, event, label)``."""
        self.registrations.media_hooks.append(hook)

    def provide(self, service: str, value: Any) -> None:
        """Shares an object with other modules under a name."""
        self.registrations.services[service] = value

    def service(self, name: str) -> Any | None:
        """An object another module shared with :meth:`provide`, or None."""
        return self._core.services.get(name)

    # ------------------------------------------------------------------ shell

    @property
    def settings(self) -> "Settings":
        """Shell settings (Matrix account, rooms, relay group, network)."""
        return self._core.settings

    @property
    def legacy_layout(self) -> bool:
        """True while the backend still uses the 0.x single config.yml."""
        return not self._core.layout.split

    @property
    def console_config(self) -> dict[str, Any]:
        """The shell's parsed config_console.yml (a copy; {} for env setups)."""
        import copy

        return copy.deepcopy(self._core.console_raw)

    @property
    def config_base(self) -> Path:
        """Folder that relative paths in config files are resolved against."""
        return self._core.layout.console_config.parent

    @property
    def layout(self) -> "Layout":
        """Where the backend's program, configs, data and modules are (2.12.0-beta.3)."""
        return self._core.layout

    @property
    def matrix_client(self) -> "AsyncClient":
        return self._core.matrix_client

    @property
    def matrix_connected(self) -> bool:
        """2.12.0-beta.23+: logged in and syncing. The shell starts modules before Matrix is
        connected and retries a failed connection after 1, 2, 4, 8 … minutes; while it is not
        connected, sending raises at once and ``ensure_room`` answers None."""
        return self._core.matrix_ready.is_set()

    async def wait_matrix(self) -> None:
        """2.12.0-beta.23+: waits until Matrix is connected (at once when it already is)."""
        await self._core.matrix_ready.wait()

    @property
    def bot_user_id(self) -> str:
        return self._core.settings.matrix_id

    @property
    def main_room_id(self) -> str:
        return self._core.main_room_id

    @property
    def relay_group(self) -> str:
        return self._core.settings.matrix_relay_group

    @property
    def http(self) -> "RouteSessions":
        """HTTP sessions that follow the selected network route."""
        return self._core.http_routes

    @property
    def route_monitor(self) -> "RouteMonitor | None":
        return self._core.route_monitor

    @property
    def update_checker(self) -> "UpdateChecker":
        return self._core.update_checker

    @property
    def command_thread(self) -> ContextVar[ThreadTarget | None]:
        """Set while a command runs, so replies land in the command's thread."""
        return self._core.command_thread

    @property
    def shutting_down(self) -> bool:
        return self._core.shutting_down

    def modules(self) -> list[dict[str, Any]]:
        """Every module the shell loaded (2.8.0+): name, version, description and state, in load order;
        2.12.0-beta.9+ also ``relations`` ({"requires" / "optional" / "replaces": [{name, min, for}]})."""
        from .modules.relations import from_manifest

        return [{"name": m.source.name, "version": m.source.version, "description": m.source.description,
                 "state": m.state, "relations": from_manifest({"name": m.source.name, "after": list(m.source.after),
                                                               **m.source.manifest})}
                for m in getattr(self._core, "modules", [])]

    async def module_catalog(self) -> list[dict[str, Any]]:
        """2.12.0-beta.9+: the newest GitHub release of every module (``name``, ``version``, ``url``,
        ``prerelease``, ``description`` (the notes' first line), ``relations``); cached like ``module check``.
        Raises on network errors."""
        from .modules.relations import from_notes

        catalog = await self._core.module_updater.catalog()
        result = []
        for release in catalog.values():
            notes = release.release.notes or ""
            first = next((line.strip().lstrip("#").strip() for line in notes.splitlines() if line.strip()), "")
            result.append({"name": release.name, "version": release.version, "url": release.release.url,
                           "prerelease": bool(getattr(release.release, "prerelease", False)),
                           "description": first[:200], "relations": from_notes(release.name, notes)})
        return result

    def disabled_modules(self) -> list[dict[str, str]]:
        """2.9.0+: modules switched off by a leading ``--`` in their file / folder name
        (``origin``, ``name``, ``version``, ``description``); they are not loaded."""
        return [dict(entry) for entry in getattr(self._core, "disabled_modules", [])]

    def admin_role(self, room: "MatrixRoom", matrix_id: str) -> str | None:
        """"owner", "admin" or None (registered admin *and* enough power level)."""
        return self._core.admin_role(room, matrix_id)

    async def send_admin_denied(self, matrix_id: str) -> None:
        await self._core.send_admin_denied(matrix_id)

    async def ensure_room(self, reference: str) -> str | None:
        """Resolves ``#alias:server`` / ``!id:server`` and joins; None on failure."""
        return await self._core.ensure_room(reference)

    async def send_room_content(
        self,
        content: dict[str, object],
        *,
        transaction_id: str | None = None,
        thread_root_event_id: str | None = None,
        reply_to_event_id: str | None = None,
        use_command_thread: bool = True,
        room_id: str | None = None,
    ) -> None:
        await self._core.send_room_content(
            content,
            transaction_id=transaction_id,
            thread_root_event_id=thread_root_event_id,
            reply_to_event_id=reply_to_event_id,
            use_command_thread=use_command_thread,
            room_id=room_id,
        )

    async def send_user_notice(
        self,
        matrix_id: str,
        text: str,
        *,
        thread_root_event_id: str | None = None,
        use_command_thread: bool = True,
    ) -> None:
        """A notice that mentions ``matrix_id`` (in the command's thread if any)."""
        await self._core.send_user_notice(
            matrix_id,
            text,
            thread_root_event_id=thread_root_event_id,
            use_command_thread=use_command_thread,
        )

    async def send_text(self, text: str, *, room_id: str | None = None) -> None:
        """Plain multi-line text in the main room (or ``room_id``)."""
        from .matrix.mentions import multiline_text_content

        await self.send_room_content(
            multiline_text_content(text), use_command_thread=False, room_id=room_id
        )

    def spawn(self, coroutine: Awaitable[Any]) -> asyncio.Task[Any]:
        """Runs a background task that is cancelled when the bot stops."""
        return self._core.spawn(coroutine)
