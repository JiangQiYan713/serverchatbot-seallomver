"""HTTP sessions for non-Matrix traffic that follow the selected route."""
from __future__ import annotations

from typing import Awaitable, Callable

import aiohttp
from aiohttp_socks import ProxyConnector

from .base import DIRECT, LOGGER, NETWORK_ERRORS, T
from .monitor import RouteMonitor


async def read_limited(response: aiohttp.ClientResponse, limit: int) -> bytes | None:
    """The whole body, or None when it is larger than ``limit`` bytes.

    ``response.content.read(n)`` returns only what has arrived so far, so
    the body is collected chunk by chunk.
    """
    data = bytearray()
    async for chunk in response.content.iter_chunked(65_536):
        data += chunk
        if len(data) > limit:
            return None
    return bytes(data)


class RetryOtherRoute(Exception):
    """Raised by a ``RouteSessions.request`` action for an answer that means
    "this route's IP is refused" (GitHub's 403 / 429 rate limit), so the
    next route is tried instead of giving up."""


class RouteSessions:
    """HTTP sessions for non-Matrix traffic that follow the selected route.

    ``request`` tries the current route first and falls back to the other
    routes on network failures and on ``RetryOtherRoute``; any other HTTP
    answer (404 and so on) is returned to the caller as-is.
    """

    def __init__(
        self,
        monitor: RouteMonitor | None,
        *,
        timeout_seconds: float,
        user_agent: str,
    ):
        self.monitor = monitor
        self.timeout = aiohttp.ClientTimeout(total=timeout_seconds)
        self.user_agent = user_agent
        self._sessions: dict[str | None, aiohttp.ClientSession] = {}

    def candidates(self) -> list[str | None]:
        return self.monitor.candidates() if self.monitor is not None else [None]

    def session(self, proxy: str | None) -> aiohttp.ClientSession:
        session = self._sessions.get(proxy)
        if session is None or session.closed:
            session = aiohttp.ClientSession(
                connector=ProxyConnector.from_url(proxy) if proxy else None,
                timeout=self.timeout,
                headers={"User-Agent": self.user_agent},
            )
            self._sessions[proxy] = session
        return session

    async def request(self, action: Callable[[aiohttp.ClientSession], Awaitable[T]]) -> T:
        last_error: BaseException | None = None
        for proxy in self.candidates():
            try:
                return await action(self.session(proxy))
            except (*NETWORK_ERRORS, RetryOtherRoute) as error:
                last_error = error
                LOGGER.debug("经 %s 请求失败: %r", proxy or DIRECT, error)
        assert last_error is not None
        raise last_error

    async def close(self) -> None:
        sessions = list(self._sessions.values())
        self._sessions.clear()
        for session in sessions:
            await session.close()
