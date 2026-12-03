"""Shell command words and parsing of #/! commands."""
from __future__ import annotations

import logging
import re

from nio import (
    RoomMessageAudio,
    RoomMessageFile,
    RoomMessageImage,
    RoomMessageVideo,
    StickerEvent,
)

LOGGER = logging.getLogger("matrix_bridge")


MATRIX_ID_PATTERN = re.compile(r"@[^\s:]+:\S+")


COMMAND_PREFIXES = frozenset({"!", "#"})


SHELL_COMMANDS = frozenset({"help", "帮助", "admin", "module"})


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


