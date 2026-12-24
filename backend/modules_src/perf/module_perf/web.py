"""The website extension: the 服务器性能历史 widget (``perf``) and GET /api/perf?server=&range=."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .metrics import BACKEND_METRICS, FEATURE, METRICS, PROXY_METRICS, RANGES, downsample, upgrade
from .backend import SERVER_ID as BACKEND


class PerfWeb:
    name = "perf"
    script = "perf.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "perf", "title": "服务器性能历史", "tier": "op",
         "description": "TPS、MSPT、CPU、内存、实体、区块、在线人数、延迟、存储的历史曲线（只能看自己有 OP 的服务器）",
         "min_w": 5, "min_h": 4, "w": 7, "h": 5,
         "dependencies": {"modules": ["MCwebsite", "perf", "MCserver"], "plugins": ["MatrixChatBridge"]}},
    ]

    def __init__(self, module: Any):
        self.module = module
        self.routes = [("GET", r"/api/perf", self.history)]

    def _error(self, status: int, message: str) -> Exception:
        return self.module.website().Error(status, message)

    def _known_servers(self) -> list[dict[str, Any]]:
        api = self.module.context.service("minecraft")
        method = getattr(api, "known_servers", None) if api is not None else None
        try:
            return list(method()) if method is not None else []
        except Exception:  # noqa: BLE001
            return []

    def _servers(self, viewer: Any) -> list[dict[str, Any]]:
        """Connected servers that answer web.perf, and servers with history; ``ops``: may read it."""
        history = self.module.store.servers()
        result, seen = [], {BACKEND}
        if viewer.is_owner and self.module.sampler is not None:     # the bot backend: owners only
            result.append({"id": BACKEND, "name": "机器人后台", "kind": "backend", "online": True, "supported": True,
                           "ops": True, "last": int(history[BACKEND] * 1000) if BACKEND in history else None})
        proxies = []
        for server in self.module.targets():
            sid = server["serverId"]
            seen.add(sid)
            if FEATURE in server["features"] or sid in history or server["kind"] == "proxy":
                (proxies if server["kind"] == "proxy" else result).append({
                    "id": sid, "name": server["displayName"], "online": True, "kind": server["kind"],
                    "supported": FEATURE in server["features"], "ops": viewer.server_op(sid),
                    "last": int(history[sid] * 1000) if sid in history else None})
        result[1 if result and result[0]["id"] == BACKEND else 0:0] = proxies   # proxies before their sub-servers
        names = {s.get("serverId"): s.get("displayName") for s in self._known_servers()}
        proxy_ids = {n["proxyId"] for n in self.module.website().networks()}
        for sid, last in sorted(history.items()):
            if sid not in seen:
                result.append({"id": sid, "name": names.get(sid) or sid, "online": False, "supported": True,
                               "kind": "proxy" if sid in proxy_ids else "server", "ops": viewer.server_op(sid),
                               "last": int(last * 1000)})
        return result

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        backend = {**BACKEND_METRICS}
        if self.module.route_monitor() is None:
            backend["network"] = {key: value for key, value in backend["network"].items() if key != "right"}
            backend["network"].update(label="网络（线路）", note="线路自动选择没有开启（network.route_selection），没有线路数据")
        options = self.module.options
        return {"servers": self._servers(viewer), "metrics": {"server": METRICS, "proxy": PROXY_METRICS, "backend": backend},
                "ranges": list(RANGES), "interval": options.interval_seconds, "keepDays": options.keep_days,
                "enabled": options.enabled}

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        raise self._error(404, "不支持")

    async def history(self, request: Any, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        server_id = request.query.get("server", "")[:64]
        if not server_id:
            raise self._error(400, "缺少服务器")
        if server_id == BACKEND:
            if not viewer.is_owner:
                raise self._error(403, "只有 owner 可以查看机器人后台的数据")
        elif not viewer.server_op(server_id):
            raise self._error(403, "你不在这台服务器的 OP 列表里，不能管理它的数据")
        span = RANGES.get(request.query.get("range", "24h"))
        if span is None:
            raise self._error(400, "时间范围无效")
        until = time.time()
        since = until - span
        samples = [(at, upgrade(data)) for at, data in self.module.store.samples(server_id, since)]
        return {"server": server_id, "since": int(since * 1000), "until": int(until * 1000),
                "points": downsample(samples, since, until), "samples": len(samples)}
