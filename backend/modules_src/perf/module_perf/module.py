"""PerfModule: options, the sampling loop and the website extension."""
from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .backend import SERVER_ID as BACKEND
from .backend import BackendSampler
from .metrics import FEATURE, _clean
from .store import PerfStore


@dataclass(frozen=True, slots=True)
class PerfOptions:
    enabled: bool = True
    interval_seconds: int = 60
    keep_days: int = 30
    legacy: bool = False        # read from config_MCwebsite.yml's performance section

    @classmethod
    def from_config(cls, raw: dict[str, Any], legacy: bool = False) -> PerfOptions:
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("enabled 必须是 true 或 false")

        def number(key: str, default: int, low: int, high: int) -> int:
            value = raw.get(key, default)
            if not isinstance(value, int) or isinstance(value, bool) or value < low:
                raise ValueError(f"{key} 必须是不小于 {low} 的整数")
            return min(value, high)
        return cls(enabled, number("interval_seconds", 60, 15, 86400), number("keep_days", 30, 1, 365), legacy)


class PerfModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: PerfOptions | None):
        super().__init__(context)
        self._options = options
        self.store: PerfStore | None = None
        self.web: Any = None
        self._tasks: list[asyncio.Task[None]] = []
        self.sampler: BackendSampler | None = None

    @property
    def options(self) -> PerfOptions:
        if self._options is not None:
            return self._options
        # no config_perf.yml: config_MCwebsite.yml's performance section, as module_MCwebsite parsed it
        website = self.website()
        legacy = website.legacy_option if website is not None else (lambda name, default=None: default)
        return PerfOptions(bool(legacy("perf_enabled", True)), int(legacy("perf_interval_seconds", 60)),
                           int(legacy("perf_keep_days", 30)), True)

    def website(self) -> Any | None:
        return self.context.service("website")

    async def start(self) -> None:
        website = self.website()
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "legacy_rows"):
            raise ModuleError("需要 module_MCwebsite 2.12.0-beta.1+：请先更新它（module update MCwebsite）")
        if self._options is not None:   # config_perf.yml as the shell made it from the example: keep the old settings
            adopted = website.adopt_section(self.context, "performance", self._options == PerfOptions())
            if adopted is not None:
                try:
                    self._options = PerfOptions.from_config(adopted)
                except (ValueError, TypeError) as error:
                    raise ModuleError(f"config_perf.yml：{error}") from error
                self.context.logger.info("已把 config_MCwebsite.yml 里 performance 的设置写进 config_perf.yml")
        _ = self.options
        self.store = PerfStore(self.context.data_dir / "perf.db")
        if not self.store.migrated():
            copied = self.store.copy_legacy(website.legacy_rows("perf_samples"))
            if copied:
                self.context.logger.info("已从 module_MCwebsite 搬来 %s 条性能记录（原来的表保留不动）", copied)
        try:
            self.sampler = BackendSampler.from_layout(getattr(self.context, "layout", None), self.context.config_base)
        except Exception:  # noqa: BLE001 - the widget then has no backend tab
            self.context.logger.warning("读取后台目录失败，服务器性能历史里不显示机器人后台", exc_info=True)
        from .web import PerfWeb
        self.web = PerfWeb(self)
        self._register()
        self._tasks = [asyncio.create_task(self._loop(), name="perf-sampler"),
                       asyncio.create_task(self._keep_registered(), name="perf-register")]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        website = self.website()
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if self.store is not None:
            self.store.close()
            self.store = None

    def _register(self) -> None:
        website = self.website()
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)

    def route_monitor(self) -> Any:
        return getattr(self.context, "route_monitor", None)

    # ------------------------------------------------------------ sampling

    async def _loop(self) -> None:
        last_purge = 0.0
        while True:
            await asyncio.sleep(self.options.interval_seconds)
            try:
                self._register()
                if self.options.enabled:
                    await self.sample()
                if time.time() - last_purge > 3600 and self.store is not None:   # samples expire also while off
                    last_purge = time.time()
                    self.store.purge(time.time() - self.options.keep_days * 86400)
            except asyncio.CancelledError:
                raise
            except Exception:
                self.context.logger.exception("服务器性能采样失败")

    def targets(self) -> list[dict[str, Any]]:
        """Servers to sample and list: the data servers and the BungeeCord proxies (``kind``)."""
        website = self.website()
        if website is None:
            return []
        result = [{**s, "kind": "server"} for s in website.data_servers()]
        seen = {s["serverId"] for s in result}
        for server in website.all_servers():
            if server.get("role") == "proxy" and server["serverId"] not in seen:
                result.append({**server, "kind": "proxy"})
        return result

    async def sample(self) -> int:
        website = self.website()
        if website is None or self.store is None:
            return 0
        store = self.store
        targets = [s for s in self.targets() if FEATURE in s["features"]]

        async def one(server: dict[str, Any], extra: dict[str, float] | None = None) -> dict[str, float] | None:
            started = time.monotonic()
            try:
                raw = await website.request(server["serverId"], "web.perf", {}, timeout=15)
            except website.Error:
                return None
            data = _clean(raw if isinstance(raw, dict) else {})
            data["linkMs"] = round((time.monotonic() - started) * 1000, 1)
            data.update(extra or {})
            store.add(server["serverId"], time.time(), data)
            return data

        # proxies first: their sample holds a fresh ping to each sub-server (sub:<name>), kept with the
        # sub-server as proxyPingMs
        proxies = [s for s in targets if s["kind"] == "proxy"]
        samples = await asyncio.gather(*(one(s) for s in proxies))
        names = {(n["proxyId"], sub["name"]): sub["serverId"] for n in website.networks()
                 for sub in n.get("servers") or [] if sub.get("serverId") and sub.get("name")} if proxies else {}
        pings: dict[str, float] = {}
        for proxy, data in zip(proxies, samples):
            for key, value in (data or {}).items():
                sid = names.get((proxy["serverId"], key[4:])) if key.startswith("sub:") else None
                if sid:
                    pings[sid] = value
        servers = [s for s in targets if s["kind"] == "server"]
        done = sum(1 for d in samples if d) + sum(1 for d in await asyncio.gather(
            *(one(s, {"proxyPingMs": pings[s["serverId"]]} if s["serverId"] in pings else None) for s in servers)) if d)
        if self.sampler is not None:
            store.add(BACKEND, time.time(), _clean(self.sampler.sample(self.route_monitor(), len(website.data_servers()))))
        return done

    async def _keep_registered(self) -> None:
        """Registers the extension again after module_MCwebsite was reloaded (it then has a new website service)."""
        while True:
            await asyncio.sleep(5)
            website = self.website()
            if website is not None and self.web is not None and not website.registered(self.web):
                website.register(self.web)


def setup(context: ModuleContext) -> PerfModule:
    raw = context.config
    if not raw:
        return PerfModule(context, None)
    try:
        return PerfModule(context, PerfOptions.from_config(raw))
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_perf.yml：{error}") from error
