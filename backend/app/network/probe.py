"""Measures one route against the homeserver and the extra probe targets."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from aiohttp_socks import ProxyConnector

from .base import DIRECT

DEFAULT_PROBE_TARGETS = {
    "GitHub": "https://github.com/robots.txt",
    "Cloudflare": "https://www.cloudflare.com/cdn-cgi/trace",
}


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
