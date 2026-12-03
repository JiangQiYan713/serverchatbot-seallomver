"""Shared HTTP pieces: ApiError, cookie / CSRF names, limits, CSP."""
from __future__ import annotations

import logging
import re
from typing import Awaitable, Callable

from aiohttp import web

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite")


COOKIE = "mcweb_session"


CSRF_HEADER = "X-Requested-With"


CSRF_VALUE = "mcweb"


PLAYER_NAME = re.compile(r"[A-Za-z0-9_.]{1,32}")


TRUSTED_SKIN = re.compile(r"https?://textures\.minecraft\.net/texture/[0-9a-fA-F]{32,128}")


ROLE_REFRESH_SECONDS = 300


OVERVIEW_TTL_SECONDS = 5


MAX_SKIN_BYTES = 48 * 1024


SKIN_APPLY_TIMEOUT = 90.0


ITEM_ID = re.compile(r"[a-z0-9_.-]{1,64}:[a-z0-9_./-]{1,128}")


ROMAN = ("", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")


GUEST_SESSIONS_PER_HOUR = 30


CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


ROLE_NAMES = {"guest": "游客", "player": "玩家", "op": "OP", "owner": "Owner"}


Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _html(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )
