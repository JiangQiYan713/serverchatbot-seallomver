"""Picks the best route for the Matrix homeserver, GitHub and Cloudflare.

Every ``interval`` seconds the monitor
1. scans local ports for HTTP / SOCKS5 proxies (Clash, v2rayN, …),
2. measures the HTTP round-trip time, directly and through each proxy, to the
   homeserver and to the extra probe targets (GitHub for updates, Cloudflare
   for certificates). ICMP ping cannot travel through a proxy, so this
   measures what the bot actually experiences;
3. switches to the route that reaches the most targets (the homeserver is
   required), and among those the one with the lowest average latency.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Iterable, TypeVar
from urllib.parse import urlsplit

import aiohttp
from aiohttp_socks import ProxyConnectionError, ProxyConnector, ProxyError, ProxyTimeoutError

T = TypeVar("T")
# Failures that say "this route is broken", as opposed to an HTTP answer.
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
_RANGE = re.compile(r"\s*(\d{1,5})\s*-\s*(\d{1,5})\s*")
_PROXY_URL = re.compile(r"(http|socks5|socks4)://[^\s/]+:\d{1,5}")
MAX_SCAN_PORTS = 4096

# Extra targets every route is measured against (name → small URL).
DEFAULT_PROBE_TARGETS = {
    "GitHub": "https://github.com/robots.txt",
    "Cloudflare": "https://www.cloudflare.com/cdn-cgi/trace",
}

DEFAULT_PORTS = (
    1080,   # generic SOCKS
    7890, 7891,             # Clash / Clash Verge mixed + SOCKS
    7897, 7898,             # Clash Verge Rev
    10808, 10809,           # v2rayN SOCKS / HTTP
    20170, 20171, 20172,    # v2rayA
    2080, 2081,             # sing-box / NekoRay
    8889,                   # Qv2ray HTTP
    33210, 33211,           # ClashX Pro
    8080,
)


def parse_ports(ports: Iterable[Any], ranges: Iterable[str]) -> tuple[int, ...]:
    result: set[int] = set()
    for port in ports:
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError(f"network.route_selection.ports 包含无效端口: {port!r}")
        result.add(port)
    for item in ranges:
        match = _RANGE.fullmatch(str(item))
        if match is None:
            raise ValueError(f"network.route_selection.port_ranges 项 {item!r} 格式应为 起始-结束")
        start, end = int(match.group(1)), int(match.group(2))
        if not 1 <= start <= end <= 65535:
            raise ValueError(f"network.route_selection.port_ranges 项 {item!r} 超出 1-65535")
        result.update(range(start, end + 1))
    if len(result) > MAX_SCAN_PORTS:
        raise ValueError(
            f"扫描端口总数 {len(result)} 超过上限 {MAX_SCAN_PORTS}，请缩小 port_ranges"
        )
    return tuple(sorted(result))


def validate_probe_targets(raw: Any) -> dict[str, str]:
    if raw is None:
        return dict(DEFAULT_PROBE_TARGETS)
    if not isinstance(raw, dict):
        raise ValueError("network.route_selection.probe_targets 必须是 名称: 网址 的配置段")
    targets: dict[str, str] = {}
    for name, url in raw.items():
        text = str(url or "").strip()
        if not text:
            continue  # an empty value switches that target off
        parts = urlsplit(text)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError(f"network.route_selection.probe_targets.{name} 不是 http(s) 网址")
        targets[str(name)[:20]] = text
    return targets


def validate_proxy_urls(values: Iterable[Any]) -> tuple[str, ...]:
    urls = []
    for value in values:
        text = str(value).strip()
        if not _PROXY_URL.fullmatch(text):
            raise ValueError(
                f"network.route_selection.extra_proxies 项 {value!r} 应形如 socks5://127.0.0.1:1080"
            )
        urls.append(text)
    return tuple(urls)


@dataclass(frozen=True, slots=True)
class RouteResult:
    proxy: str | None          # None means a direct connection
    latency_ms: float | None   # Matrix homeserver; None when the probe failed
    error: str = ""
    # (name, latency or None) for every extra probe target
    extras: tuple[tuple[str, float | None], ...] = ()

    @property
    def name(self) -> str:
        return self.proxy or DIRECT

    @property
    def ok(self) -> bool:
        """The route reaches the Matrix homeserver (required to be chosen)."""
        return self.latency_ms is not None

    @property
    def reachable(self) -> int:
        """How many targets answer, the homeserver included."""
        if not self.ok:
            return 0
        return 1 + sum(1 for _, latency in self.extras if latency is not None)

    @property
    def total(self) -> int:
        return 1 + len(self.extras)

    @property
    def score_ms(self) -> float:
        """Average latency over the targets this route reaches."""
        values = [self.latency_ms or 0.0, *(v for _, v in self.extras if v is not None)]
        return sum(values) / len(values)

    def sort_key(self) -> tuple[Any, ...]:
        return (not self.ok, -self.reachable, self.score_ms if self.ok else 0, self.name)

    def describe_targets(self) -> str:
        parts = []
        for name, latency in self.extras:
            parts.append(f"{name} {latency:.0f}ms" if latency is not None else f"{name} ✗")
        return "，".join(parts)


async def detect_proxy(host: str, port: int, target: tuple[str, int], timeout: float) -> str | None:
    """Returns ``socks5://host:port`` or ``http://host:port`` if a proxy answers."""
    if not await _port_open(host, port, timeout):
        return None
    if await _speaks_socks5(host, port, timeout):
        return f"socks5://{host}:{port}"
    if await _speaks_http_connect(host, port, target, timeout):
        return f"http://{host}:{port}"
    return None


async def _port_open(host: str, port: int, timeout: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    await _close(writer)
    return True


async def _speaks_socks5(host: str, port: int, timeout: float) -> bool:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        writer.write(b"\x05\x01\x00")  # version 5, one method: no authentication
        await writer.drain()
        reply = await asyncio.wait_for(reader.readexactly(2), timeout)
        return reply == b"\x05\x00"
    except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError):
        return False
    finally:
        await _close(writer)


async def _speaks_http_connect(
    host: str, port: int, target: tuple[str, int], timeout: float
) -> bool:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    try:
        authority = f"{target[0]}:{target[1]}"
        writer.write(f"CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n".encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout * 3)
        parts = line.split()
        return len(parts) >= 2 and parts[0].startswith(b"HTTP/1.") and parts[1] == b"200"
    except (OSError, asyncio.TimeoutError):
        return False
    finally:
        await _close(writer)


async def _close(writer: asyncio.StreamWriter) -> None:
    writer.close()
    try:
        await writer.wait_closed()
    except (OSError, asyncio.TimeoutError):
        pass


async def measure(url: str, proxy: str | None, timeout: float, attempts: int = 2) -> RouteResult:
    """Best HTTP round-trip over ``attempts`` requests on one connection."""
    connector = ProxyConnector.from_url(proxy) if proxy else None
    best: float | None = None
    error = ""
    try:
        async with aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=timeout),
            headers={"User-Agent": "MatrixChatBridge-route-probe"},
        ) as session:
            for _ in range(attempts):
                started = time.perf_counter()
                async with session.get(url) as response:
                    await response.read()
                    if response.status >= 500:
                        raise RuntimeError(f"HTTP {response.status}")
                elapsed = (time.perf_counter() - started) * 1000
                best = elapsed if best is None else min(best, elapsed)
    except asyncio.TimeoutError:
        error = "超时"
    except Exception as exc:  # any failure just marks the route unusable
        error = type(exc).__name__ if not str(exc) else str(exc)[:80]
    if best is not None:
        return RouteResult(proxy, round(best, 1))
    return RouteResult(proxy, None, error or "失败")


class RouteMonitor:
    def __init__(
        self,
        homeserver: str,
        *,
        interval_seconds: int,
        probe_timeout_seconds: int,
        switch_margin_ms: int,
        include_direct: bool,
        scan_host: str,
        ports: tuple[int, ...],
        extra_proxies: tuple[str, ...],
        log_each_scan: bool,
        probe_targets: dict[str, str] | None = None,
    ):
        self.probe_targets = dict(probe_targets or {})
        self.probe_url = homeserver.rstrip("/") + "/_matrix/client/versions"
        parts = urlsplit(homeserver)
        self.target = (parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80))
        self.interval = interval_seconds
        self.timeout = probe_timeout_seconds
        self.margin = switch_margin_ms
        self.include_direct = include_direct
        self.scan_host = scan_host
        self.ports = ports
        self.extra_proxies = extra_proxies
        self.log_each_scan = log_each_scan
        self.results: list[RouteResult] = []
        self.current: str | None = None  # proxy URL in use; None = direct
        self.last_scan: datetime | None = None
        self._lock = asyncio.Lock()
        self._client: Any = None
        self._task: asyncio.Task[None] | None = None
        self._pending_closes: dict[asyncio.Task[None], Any] = {}

    def attach(self, client: Any) -> None:
        self._client = client

    async def scan(self) -> list[RouteResult]:
        async with self._lock:
            semaphore = asyncio.Semaphore(256)

            async def detect(port: int) -> str | None:
                async with semaphore:
                    return await detect_proxy(self.scan_host, port, self.target, 0.8)

            found = await asyncio.gather(*(detect(port) for port in self.ports))
            candidates: list[str | None] = [None] if self.include_direct else []
            for proxy in [*filter(None, found), *self.extra_proxies]:
                if proxy not in candidates:
                    candidates.append(proxy)
            results = list(await asyncio.gather(
                *(self._measure_route(proxy) for proxy in candidates)
            ))
            results.sort(key=RouteResult.sort_key)
            self.results = results
            self.last_scan = datetime.now()
            await self._choose(results)
            if self.log_each_scan:
                LOGGER.info("%s", self.summary())
            return results

    async def _measure_route(self, proxy: str | None) -> RouteResult:
        main, *extras = await asyncio.gather(
            measure(self.probe_url, proxy, self.timeout),
            *(measure(url, proxy, self.timeout) for url in self.probe_targets.values()),
        )
        return RouteResult(
            proxy, main.latency_ms, main.error,
            tuple(zip(self.probe_targets, (r.latency_ms for r in extras))),
        )

    async def _choose(self, results: list[RouteResult]) -> None:
        working = sorted((r for r in results if r.ok), key=RouteResult.sort_key)
        if not working:
            LOGGER.warning("所有线路都无法连接 Matrix 服务器，保持当前线路 %s", self.current or DIRECT)
            return
        best = working[0]
        current = next((r for r in working if r.proxy == self.current), None)
        # Routes that reach more targets always win; among equals, switch
        # only for a meaningful gain so similar routes do not flap.
        if (
            current is not None
            and current.reachable >= best.reachable
            and current.score_ms - best.score_ms < self.margin
        ):
            return
        if best.proxy != self.current:
            LOGGER.info(
                "切换线路：%s → %s（可达 %d/%d，平均 %.0f ms）",
                self.current or DIRECT, best.name, best.reachable, best.total, best.score_ms,
            )
            await self.apply(best.proxy)

    async def apply(self, proxy: str | None) -> None:
        self.current = proxy
        client = self._client
        if client is None or getattr(client, "proxy", None) == proxy:
            return
        old_session = getattr(client, "client_session", None)
        client.proxy = proxy
        # matrix-nio creates a new session (with the new proxy) on the next
        # request. The old one may still carry the sync long-poll, so it is
        # closed only after that request has had time to finish.
        client.client_session = None
        if old_session is not None:
            task = asyncio.create_task(self._close_later(old_session))
            self._pending_closes[task] = old_session
            task.add_done_callback(lambda done: self._pending_closes.pop(done, None))

    @staticmethod
    async def _close_later(session: Any, delay: float = 90) -> None:
        await asyncio.sleep(delay)
        await session.close()

    def candidates(self) -> list[str | None]:
        """Routes to try for other HTTP traffic (GitHub, Cloudflare, Mojang):
        the current one first, then every other route that reached anything
        (best first), then direct."""
        routes: list[str | None] = [self.current]
        ranked = sorted(
            (r for r in self.results if r.ok or any(v is not None for _, v in r.extras)),
            key=lambda r: -(r.ok + sum(1 for _, v in r.extras if v is not None)),
        )
        for result in ranked:
            if result.proxy not in routes:
                routes.append(result.proxy)
        if None not in routes:
            routes.append(None)
        return routes

    def summary(self) -> str:
        parts = []
        for result in self.results:
            mark = " ★" if result.proxy == self.current and result.ok else ""
            value = f"{result.latency_ms:.0f}ms" if result.ok else result.error
            if result.extras:
                value += f" [{result.reachable}/{result.total}]"
            parts.append(f"{result.name} {value}{mark}")
        usable = sum(1 for r in self.results if r.ok)
        return (
            f"线路检测（可用 {usable}/{len(self.results)}）：" + "｜".join(parts)
            + f"；当前使用 {self.current or DIRECT}"
        )

    def describe(self) -> list[str]:
        if self.last_scan is None:
            return ["尚未完成线路检测。"]
        lines = [
            f"上次检测：{self.last_scan:%Y-%m-%d %H:%M:%S}，每 {self.interval} 秒检测一次",
            "目标：" + "、".join([f"Matrix {self.probe_url}", *(
                f"{name} {url}" for name, url in self.probe_targets.items()
            )]),
            "优先选择能连通全部目标的线路，其次平均延迟最低（Matrix 必须可达）",
            f"扫描端口：{self.scan_host} 上 {len(self.ports)} 个端口",
        ]
        for index, result in enumerate(self.results, 1):
            state = (
                f"Matrix {result.latency_ms:>5.0f} ms" if result.ok
                else f"Matrix 不可用（{result.error}）"
            )
            if result.extras:
                state += f"；{result.describe_targets()}"
                if result.ok:
                    state += f"；可达 {result.reachable}/{result.total}，平均 {result.score_ms:.0f} ms"
            mark = "  ← 当前" if result.proxy == self.current and result.ok else ""
            lines.append(f"  {index}. {result.name:<28} {state}{mark}")
        if not self.results:
            lines.append("  （没有发现任何线路）")
        return lines

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="route-monitor")

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.scan()
            except Exception:
                LOGGER.exception("线路检测失败")

    async def close(self) -> None:
        pending = dict(self._pending_closes)
        tasks = [t for t in [self._task, *pending] if t is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for session in pending.values():
            await session.close()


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
