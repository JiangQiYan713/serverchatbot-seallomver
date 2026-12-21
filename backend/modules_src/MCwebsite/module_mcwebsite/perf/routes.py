"""服务器性能历史 (2.10.0): every ``performance.interval_seconds`` the website asks each server for
web.perf (TPS, MSPT, CPU, memory, entities, chunks, players' ping, disk, world size) and keeps the
samples for ``performance.keep_days``. Only OPs of a server (and owners) may read its history.

Latency, three kinds, none of which needs an address: the players' own ping as the server sees it
(average / highest), the round trip backend → plugin → backend of the sample request, and for a
sub-server behind a BungeeCord proxy the proxy's ping to it.

2.11.0-beta.3: three kinds of tab, each with its own query list (KIND_METRICS): game servers, BungeeCord
proxies (plugin 2.12.0-beta.3+: players, sub-servers reachable and the proxy's ping to them, no TPS or
worlds) and the bot backend itself (perf/backend.py, owners only).
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import Session
from .backend import SERVER_ID as BACKEND

RANGES = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}
MAX_POINTS = 360
FEATURE = "web_perf"
# What the plugin sends (and the backend adds): key → kept as a number
KEYS = ("tps", "mspt", "cpuProcess", "cpuSystem", "cores", "memUsedMb", "memMaxMb", "entities", "chunks", "players",
        "pingAvg", "pingMax", "linkMs", "proxyPingMs", "diskFreeGb", "worldsGb", "mainCore",
        # proxies (2.11.0-beta.3)
        "serversUp", "serversTotal", "subPingAvg", "subPingMax", "folderGb",
        # the backend (2.11.0-beta.3)
        "matrixMs", "routesOk", "routesTotal", "mcLinks", "programMb", "moduleMb", "dataMb", "configMb", "logsMb")
# Keys with a name (2.11.0-beta.4): probe:<target> (backend), data:<module> (backend), world:<folder> (Paper),
# sub:<sub-server> (proxy), core:<n> / pin:<n> (CPU cores, Linux)
NAMED_KEY = re.compile(r"(probe|data|world|sub|core|pin):[^\x00-\x1f]{1,40}")
HIGHEST = {"pingMax", "subPingMax"}     # a bucket shows its highest value, not the average
LAST = {"mainCore"}                     # … or its newest one (a core number is not averaged)
CORES = "cores"                         # a metric with "cores": the core list under the chart
# Counts: a bucket shows its average rounded (no 0.25 players; 2.11.0-beta.7)
COUNTS = {"players", "entities", "chunks", "serversUp", "serversTotal", "routesOk", "routesTotal", "mcLinks", "cores"}
# The query list of the widget: id → label, the left y axis (unit, "series" drawn, "named": prefix → label pattern
# with {0} = the name, "optional": shown only with data, "integer": whole-number axis, "max") and, for two kinds
# of value over the same time (2.11.0-beta.7), the same for a "right" y axis
STORAGE_NOTE = "以前记录的磁盘已用 / 总量已经换算成剩余空间"
PING_NOTE = ("玩家：服务器看到的玩家延迟。后台↔插件往返：机器人后台向插件要一次数据的往返时间。"
             "Bungee代理-本服：代理像服务器列表那样 ping 本服的往返时间（代理每 30 秒 ping 一次子服，采样时直接用它最近一次的结果，"
             "不会另外再 ping；只有在代理后面的子服才有，需要代理装 2.12.0-beta.4+ 插件）。")
CPU = {"unit": "%", "series": {"cpuProcess": "服务端进程", "cpuSystem": "整台机器"}, "max": 100, CORES: True}
MEMORY = {"unit": "MB", "series": {"memUsedMb": "内存已用", "memMaxMb": "内存上限"}}
METRICS: dict[str, dict[str, Any]] = {
    "tps": {"label": "TPS / MSPT", "unit": "", "series": {"tps": "TPS"}, "max": 20,
            "right": {"unit": "ms", "series": {"mspt": "MSPT（每刻耗时）"}}},
    "cpu": {"label": "CPU / 内存", **CPU, "right": MEMORY},
    "world": {"label": "已加载区块 / 实体数", "unit": "", "series": {"chunks": "已加载区块"}, "integer": True,
              "right": {"unit": "", "series": {"entities": "实体数"}, "integer": True}},
    "players": {"label": "在线人数 / 延迟", "unit": "", "series": {"players": "在线人数"}, "integer": True,
                "right": {"unit": "ms", "series": {"pingAvg": "玩家平均延迟", "pingMax": "玩家最高延迟",
                                                   "linkMs": "后台↔插件往返", "proxyPingMs": "Bungee代理-本服"}},
                "note": PING_NOTE},
    "storage": {"label": "存储", "unit": "GB", "series": {"diskFreeGb": "磁盘剩余空间", "worldsGb": "世界文件夹合计（旧插件）"},
                "named": {"world:": "世界-{0} 文件夹"}, "optional": ["worldsGb"], "note": STORAGE_NOTE},
}
PROXY_METRICS: dict[str, dict[str, Any]] = {
    "players": {"label": "在线人数 / 子服", "unit": "", "integer": True,
                "series": {"players": "整个群组在线", "serversUp": "可以连上的子服", "serversTotal": "全部子服"}},
    # the per-sub-server lines; their average / slowest (subPingAvg / subPingMax) are still stored, not drawn twice
    "ping": {"label": "延迟", "unit": "ms", "series": {"pingAvg": "玩家平均", "pingMax": "玩家最高", "linkMs": "后台↔插件往返"},
             "named": {"sub:": "Bungee代理-{0}"}},
    "cpu": {"label": "CPU / 内存", **CPU, "series": {"cpuProcess": "代理进程", "cpuSystem": "整台机器"}, "right": MEMORY},
    "storage": {"label": "存储", "unit": "GB", "series": {"diskFreeGb": "磁盘剩余空间", "folderGb": "代理文件夹"},
                "note": STORAGE_NOTE},
}
BACKEND_METRICS: dict[str, dict[str, Any]] = {
    "network": {"label": "网络（线路）/ 可用线路", "unit": "ms", "series": {"matrixMs": "Matrix"}, "named": {"probe:": "{0}"},
                "right": {"unit": "", "series": {"routesOk": "可用线路", "routesTotal": "全部线路"}, "integer": True}},
    "links": {"label": "已连接的 MC 服务器", "unit": "", "series": {"mcLinks": "服务器"}, "integer": True},
    "cpu": {"label": "CPU / 内存", **CPU, "series": {"cpuProcess": "后台进程", "cpuSystem": "整台机器"},
            "right": {"unit": "MB", "series": {"memUsedMb": "后台进程内存", "memMaxMb": "整台机器内存"}}},
    "files": {"label": "文件占用", "unit": "MB", "series": {
        "programMb": "程序本体", "moduleMb": "模块", "dataMb": "总数据", "configMb": "配置", "logsMb": "日志",
        # 2.11.0-beta.5: the website's shared files (共享文件) on their own
        "data:MCwebsite": "数据-MCwebsite（不含 share）", "data:MCwebsite/share": "数据-MCwebsite（仅 share）"},
              "named": {"data:": "数据-{0}"}, "optional": ["data:MCwebsite", "data:MCwebsite/share"]},
    # 2.11.0-beta.5: no disk page for the backend (only the free space of the bot's own machine)
}


def upgrade(data: dict[str, Any]) -> dict[str, Any]:
    """2.11.0-beta.4: disk used + total (older samples and plugins) → the free space."""
    total, used = data.pop("diskTotalGb", None), data.pop("diskUsedGb", None)
    if "diskFreeGb" not in data and _number(total) and _number(used):
        data["diskFreeGb"] = round(max(0.0, float(total) - float(used)), 3)
    return data


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value and abs(value) < 1e12


def _clean(raw: dict[str, Any]) -> dict[str, float]:
    raw = upgrade(dict(raw))
    result = {key: round(float(raw[key]), 3) for key in KEYS if _number(raw.get(key))}
    result.update({key: round(float(value), 3) for key, value in raw.items()
                   if isinstance(key, str) and NAMED_KEY.fullmatch(key) and _number(value)})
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
        for key in dict.fromkeys(k for _, d in group for k in d):
            values = [d[key] for _, d in group if key in d]
            if values:
                # the highest ping of a bucket is its highest one; everything else is averaged
                merged[key] = (values[-1] if key in LAST or key.startswith("pin:")
                               else max(values) if key in HIGHEST
                               else round(sum(values) / len(values)) if key in COUNTS
                               else round(sum(values) / len(values), 3))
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

    def _perf_targets(self) -> list[dict[str, Any]]:
        """Servers to sample and list: the data servers and (2.11.0-beta.4) the BungeeCord proxies, which
        data_servers() leaves out. ``kind`` is "proxy" or "server"."""
        result = [{**s, "kind": "server"} for s in self.data_servers()]
        seen = {s["serverId"] for s in result}
        for server in self._servers():
            if server.get("role") == "proxy" and server["serverId"] not in seen:
                result.append({**server, "kind": "proxy"})
        return result

    def _sub_server_ids(self) -> dict[tuple[str, str], str]:
        """(proxy id, sub-server name on the proxy) → the sub-server's own server id."""
        return {(network["proxyId"], sub["name"]): sub["serverId"] for network in self.networks()
                for sub in network.get("servers") or [] if sub.get("serverId") and sub.get("name")}

    async def sample_performance(self) -> int:
        targets = [s for s in self._perf_targets() if FEATURE in s["features"]]

        async def one(server: dict[str, Any], extra: dict[str, float] | None = None) -> dict[str, float] | None:
            started = time.monotonic()
            try:
                raw = await self._request(server["serverId"], "web.perf", {}, timeout=15)
            except ApiError:
                return None
            data = _clean(raw if isinstance(raw, dict) else {})
            data["linkMs"] = round((time.monotonic() - started) * 1000, 1)
            data.update(extra or {})
            self.store.add_perf_sample(server["serverId"], time.time(), data)
            return data

        # proxies first: their sample holds a fresh ping to each sub-server (sub:<name>), stored with the
        # sub-server as proxyPingMs. 2.11.0-beta.4: no longer the ping in the proxy's status message, which
        # older proxy plugins only sent again when a sub-server went up or down (it could stay at one value).
        proxies = [s for s in targets if s["kind"] == "proxy"]
        samples = await asyncio.gather(*(one(s) for s in proxies))
        names = self._sub_server_ids() if proxies else {}
        pings: dict[str, float] = {}
        for proxy, data in zip(proxies, samples):
            for key, value in (data or {}).items():
                sid = names.get((proxy["serverId"], key[4:])) if key.startswith("sub:") else None
                if sid:
                    pings[sid] = value
        servers = [s for s in targets if s["kind"] == "server"]
        done = sum(1 for d in samples if d) + sum(1 for d in await asyncio.gather(
            *(one(s, {"proxyPingMs": pings[s["serverId"]]} if s["serverId"] in pings else None) for s in servers)) if d)
        sampler = getattr(self, "backend_sampler", None)
        if sampler is not None:
            monitor = self.route_monitor() if callable(getattr(self, "route_monitor", None)) else None
            self.store.add_perf_sample(BACKEND, time.time(), _clean(sampler.sample(monitor, len(self.data_servers()))))
        return done

    def _perf_servers(self, session: Session) -> list[dict[str, Any]]:
        """Connected servers that answer web.perf, and servers that have history; ``ops``: may read it.
        A proxy whose plugin is too old is listed (disabled) too."""
        history = self.store.perf_servers()
        result, seen = [], {BACKEND}
        if session.owner and getattr(self, "backend_sampler", None) is not None:   # the bot backend: owners only
            result.append({"id": BACKEND, "name": "机器人后台", "kind": "backend", "online": True, "supported": True,
                           "ops": True, "last": int(history[BACKEND] * 1000) if BACKEND in history else None})
        proxies = []
        for server in self._perf_targets():
            sid = server["serverId"]
            seen.add(sid)
            if FEATURE in server["features"] or sid in history or server["kind"] == "proxy":
                (proxies if server["kind"] == "proxy" else result).append({
                    "id": sid, "name": server["displayName"], "online": True, "kind": server["kind"],
                    "supported": FEATURE in server["features"], "ops": session.server_op(sid),
                    "last": int(history[sid] * 1000) if sid in history else None})
        result[1 if result and result[0]["id"] == BACKEND else 0:0] = proxies   # proxies before their sub-servers
        names = {s.get("serverId"): s.get("displayName") for s in self._known_servers()}
        proxy_ids = {n["proxyId"] for n in self.networks()}
        for sid, last in sorted(history.items()):
            if sid not in seen:
                result.append({"id": sid, "name": names.get(sid) or sid, "online": False, "supported": True,
                               "kind": "proxy" if sid in proxy_ids else "server", "ops": session.server_op(sid),
                               "last": int(last * 1000)})
        return result

    def _known_servers(self) -> list[dict[str, Any]]:
        api = self.minecraft()
        method = getattr(api, "known_servers", None) if api is not None else None
        try:
            return list(method()) if method is not None else []
        except Exception:  # noqa: BLE001
            return []

    async def _widget_perf(self, session: Session) -> dict[str, Any]:
        backend = {**BACKEND_METRICS}
        monitor = self.route_monitor() if callable(getattr(self, "route_monitor", None)) else None
        if monitor is None:
            backend["network"] = {key: value for key, value in backend["network"].items() if key != "right"}
            backend["network"].update(label="网络（线路）", note="线路自动选择没有开启（network.route_selection），没有线路数据")
        return {"servers": self._perf_servers(session), "metrics": {"server": METRICS, "proxy": PROXY_METRICS,
                                                                    "backend": backend}, "ranges": list(RANGES),
                "interval": self.options.perf_interval_seconds, "keepDays": self.options.perf_keep_days,
                "enabled": self.options.perf_enabled}

    async def perf_history(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        server_id = request.query.get("server", "")[:64]
        if not server_id:
            raise ApiError(400, "缺少服务器")
        if server_id == BACKEND:
            if not session.owner:
                raise ApiError(403, "只有 owner 可以查看机器人后台的数据")
        else:
            self.require_server_op(session, server_id)
        span = RANGES.get(request.query.get("range", "24h"))
        if span is None:
            raise ApiError(400, "时间范围无效")
        until = time.time()
        since = until - span
        samples = [(at, upgrade(data)) for at, data in self.store.perf_samples(server_id, since)]
        return web.json_response({"server": server_id, "since": int(since * 1000), "until": int(until * 1000),
                                  "points": downsample(samples, since, until), "samples": len(samples)})
