"""Finds HTTP / SOCKS5 proxies on local ports (Clash, v2rayN, …)."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Iterable

_RANGE = re.compile(r"\s*(\d{1,5})\s*-\s*(\d{1,5})\s*")


_PROXY_URL = re.compile(r"(http|socks5|socks4)://[^\s/]+:\d{1,5}")


MAX_SCAN_PORTS = 4096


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
