"""服务器性能历史 (2.10.0): every ``performance.interval_seconds`` the website asks each server for
web.perf (TPS, MSPT, CPU, memory, entities, chunks, players' ping, disk, world size) and keeps the
samples for ``performance.keep_days``. Only OPs of a server (and owners) may read its history.

Latency, three kinds, none of which needs an address: the players' own ping as the server sees it
(average / highest), the round trip backend → plugin → backend of the sample request, and for a
sub-server behind a BungeeCord proxy the proxy's ping to it.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import Session

RANGES = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
MAX_POINTS = 360
FEATURE = "web_perf"
# What the plugin sends (and the backend adds): key → kept as a number
KEYS = ("tps", "mspt", "cpuProcess", "cpuSystem", "cores", "memUsedMb", "memMaxMb", "entities", "chunks", "players",
        "pingAvg", "pingMax", "linkMs", "proxyPingMs", "diskUsedGb", "diskTotalGb", "worldsGb")
# The query list of the widget: id → (label, unit, the keys drawn)
METRICS: dict[str, dict[str, Any]] = {
    "tps": {"label": "TPS", "unit": "", "series": {"tps": "TPS"}, "max": 20},
    "mspt": {"label": "MSPT（每刻耗时）", "unit": "ms", "series": {"mspt": "MSPT"}},
    "cpu": {"label": "CPU", "unit": "%", "series": {"cpuProcess": "服务端进程", "cpuSystem": "整台机器"}, "max": 100},
    "memory": {"label": "内存", "unit": "MB", "series": {"memUsedMb": "已用", "memMaxMb": "上限"}},
    "entities": {"label": "实体数", "unit": "", "series": {"entities": "实体"}},
    "chunks": {"label": "已加载区块", "unit": "", "series": {"chunks": "区块"}},
    "players": {"label": "在线人数", "unit": "", "series": {"players": "玩家"}},
    "ping": {"label": "延迟", "unit": "ms", "series": {"pingAvg": "玩家平均", "pingMax": "玩家最高",
                                                        "linkMs": "后台↔插件往返", "proxyPingMs": "代理→本服"}},
    "storage": {"label": "存储", "unit": "GB", "series": {"diskUsedGb": "磁盘已用", "diskTotalGb": "磁盘总量",
                                                          "worldsGb": "世界文件夹"}},
}


def _clean(raw: dict[str, Any]) -> dict[str, float]:
    result = {}
    for key in KEYS:
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) < 1e12:
            result[key] = round(float(value), 3)
    return result


def downsample(samples: list[tuple[float, dict[str, Any]]], since: float, until: float,
               points: int = MAX_POINTS) -> list[dict[str, Any]]:
    """Averages per time bucket so a long range stays at most ``points`` points."""
    if len(samples) <= points:
        return [{"at": int(at * 1000), **data} for at, data in samples]
    width = max(1.0, (until - since) / points)
    buckets: dict[int, list[tuple[float, dict[str, Any]]]] = {}
    for at, data in samples:
        buckets.setdefault(int((at - since) // width), []).append((at, data))
    result = []
    for index in sorted(buckets):
        group = buckets[index]
        merged: dict[str, Any] = {"at": int(sum(a for a, _ in group) / len(group) * 1000)}
        for key in KEYS:
            values = [d[key] for _, d in group if key in d]
            if values:
                # the highest ping of a bucket is its highest one; everything else is averaged
                merged[key] = round(max(values) if key == "pingMax" else sum(values) / len(values), 3)
        result.append(merged)
    return result


class PerfRoutes:
    """The sampling loop, /api/widget/perf and GET /api/perf?server=&range=."""

    async def perf_loop(self) -> None:
        last_purge = 0.0
        while True:
            await asyncio.sleep(self.options.perf_interval_seconds)
            try:
                if self.options.perf_enabled:
                    await self.sample_performance()
                if time.time() - last_purge > 3600:    # also while sampling is off: old samples still expire
                    last_purge = time.time()
                    self.store.purge_perf(time.time() - self.options.perf_keep_days * 86400)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.exception("服务器性能采样失败")

    def _proxy_pings(self) -> dict[str, float]:
        result = {}
        for network in self.networks():
            for sub in network.get("servers") or []:
                if sub.get("serverId") and isinstance(sub.get("pingMs"), (int, float)):
                    result[sub["serverId"]] = float(sub["pingMs"])
        return result

    async def sample_performance(self) -> int:
        servers = [s for s in self.data_servers() if FEATURE in s["features"]]
        pings = self._proxy_pings()

        async def one(server: dict[str, Any]) -> bool:
            started = time.monotonic()
            try:
                raw = await self._request(server["serverId"], "web.perf", {}, timeout=15)
            except ApiError:
                return False
            data = _clean(raw if isinstance(raw, dict) else {})
            data["linkMs"] = round((time.monotonic() - started) * 1000, 1)
            if server["serverId"] in pings:
                data["proxyPingMs"] = pings[server["serverId"]]
            self.store.add_perf_sample(server["serverId"], time.time(), data)
            return True

        return sum(await asyncio.gather(*(one(s) for s in servers)))

    def _perf_servers(self, session: Session) -> list[dict[str, Any]]:
        """Connected servers that answer web.perf, and servers that have history; ``ops``: may read it."""
        history = self.store.perf_servers()
        result, seen = [], set()
        for server in self.data_servers():
            sid = server["serverId"]
            seen.add(sid)
            if FEATURE in server["features"] or sid in history:
                result.append({"id": sid, "name": server["displayName"], "online": True,
                               "supported": FEATURE in server["features"], "ops": session.server_op(sid),
                               "last": int(history[sid] * 1000) if sid in history else None})
        names = {s.get("serverId"): s.get("displayName") for s in self._known_servers()}
        for sid, last in sorted(history.items()):
            if sid not in seen:
                result.append({"id": sid, "name": names.get(sid) or sid, "online": False, "supported": True,
                               "ops": session.server_op(sid), "last": int(last * 1000)})
        return result

    def _known_servers(self) -> list[dict[str, Any]]:
        api = self.minecraft()
        method = getattr(api, "known_servers", None) if api is not None else None
        try:
            return list(method()) if method is not None else []
        except Exception:  # noqa: BLE001
            return []

    async def _widget_perf(self, session: Session) -> dict[str, Any]:
        return {"servers": self._perf_servers(session), "metrics": METRICS, "ranges": list(RANGES),
                "interval": self.options.perf_interval_seconds, "keepDays": self.options.perf_keep_days,
                "enabled": self.options.perf_enabled}

    async def perf_history(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        server_id = request.query.get("server", "")[:64]
        if not server_id:
            raise ApiError(400, "缺少服务器")
        self.require_server_op(session, server_id)
        span = RANGES.get(request.query.get("range", "24h"))
        if span is None:
            raise ApiError(400, "时间范围无效")
        until = time.time()
        since = until - span
        samples = self.store.perf_samples(server_id, since)
        return web.json_response({"server": server_id, "since": int(since * 1000), "until": int(until * 1000),
                                  "points": downsample(samples, since, until), "samples": len(samples)})
