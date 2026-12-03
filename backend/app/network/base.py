"""Shared pieces: logger, the failures that mean "this route is broken", the name of the direct route."""
from __future__ import annotations

import asyncio
import logging
from typing import TypeVar

import aiohttp
from aiohttp_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError

T = TypeVar("T")


NETWORK_ERRORS = (
    aiohttp.ClientConnectionError,
    asyncio.TimeoutError,
    OSError,
    ProxyError,
    ProxyConnectionError,
    ProxyTimeoutError,
)


LOGGER = logging.getLogger("matrix_bridge.network")


DIRECT = "直连"
