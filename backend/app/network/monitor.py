"""RouteMonitor: rescans, ranks and switches the route (VPN-scan)."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from .base import DIRECT, LOGGER
from .probe import RouteResult, measure
from .scan import detect_proxy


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
