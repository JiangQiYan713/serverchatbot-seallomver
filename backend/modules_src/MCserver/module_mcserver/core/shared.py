"""Constants and small state records shared by the MinecraftModule mixins."""
from __future__ import annotations

import asyncio
import logging
import re
import string
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from ..commands.online_board import BoardPlayer

LOGGER = logging.getLogger("matrix_bridge.mcserver")


SERVER_ID_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,64}")


MATRIX_ID_PATTERN = re.compile(r"@[^\s:]+:\S+")


PLAYER_NAME_PATTERN = re.compile(r"[A-Za-z0-9_.\-]{1,32}")


TOKEN_ALPHABET = string.ascii_letters + string.digits


PLAYER_EVENT_TYPES = {
    "player_join",
    "player_quit",
    "player_chat",
    "player_death",
    "player_advancement",
}


COMMAND_PREFIXES = frozenset({"!", "#"})


PING_QUERY_TIMEOUT_SECONDS = 3.0


MAX_BINDING_QUERY = 64


UNBOUND_SWITCHES = {
    "player_chat": ("unbound_send_chat", "send_chat"),
    "player_join": ("unbound_send_join_quit", "send_join_quit"),
    "player_quit": ("unbound_send_join_quit", "send_join_quit"),
    "player_death": ("unbound_send_death", "send_death"),
    "player_advancement": ("unbound_send_advancement", "send_advancement"),
}


EVENT_ROOM_KINDS = {
    "player_chat": "chat",
    "player_join": "join_quit",
    "player_quit": "join_quit",
    "player_death": "death",
    "player_advancement": "advancement",
}


MATRIX_COMMANDS = ("bind", "list", "server", "avatar", "reconnect", "ping", "online")


MATRIX_COMMAND_ALIASES = {"online": ("在线榜",)}


InGameCommand = Callable[[str, str, str, str], Awaitable[None]]


def ingame_command(text: str) -> str | None:
    if len(text) < 2 or text[0] not in COMMAND_PREFIXES:
        return None
    return text[1:].split(maxsplit=1)[0].casefold()


@dataclass(frozen=True, slots=True)
class BindToken:
    matrix_id: str
    expires_at: float
    thread_root_event_id: str | None = None


@dataclass(slots=True)
class ReconnectActivity:
    joined_at: float | None = None
    qualifying_quits: list[float] = field(default_factory=list)
    rapid_quits: list[float] = field(default_factory=list)


@dataclass(slots=True)
class ServerHealthState:
    connected: bool = False
    outage_started_at: float | None = None
    offline_notice_sent: bool = False
    generation: int = 0
    pending_task: asyncio.Task[None] | None = None
    last_notice_at: float = 0.0
    planned_shutdown: bool = False


@dataclass(slots=True)
class PendingOnlineBoard:
    expected: set[str]
    results: dict[str, tuple[int, tuple[BoardPlayer, ...]]] = field(default_factory=dict)
    complete: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass(frozen=True, slots=True)
class PingSample:
    round_trip_ms: int
    online_count: int
    players: tuple[tuple[str, int | None], ...]
    tps_1m: float | None
    mspt: float | None
