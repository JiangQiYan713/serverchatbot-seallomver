"""PluginsModule: options and the website extension."""
from __future__ import annotations

import asyncio
import contextlib
import shutil
from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .latest import LatestVersions


@dataclass(frozen=True, slots=True)
class PluginsOptions:
    check_latest: bool = True
    cache_seconds: int = 12 * 3600

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> PluginsOptions:
        check = raw.get("check_latest", True)
        hours = raw.get("cache_hours", 12)
        if not isinstance(check, bool):
            raise ValueError("check_latest 必须是 true 或 false")
        if not isinstance(hours, int) or isinstance(hours, bool) or not 1 <= hours <= 24 * 30:
            raise ValueError("cache_hours 必须是 1–720 的整数")
        return cls(check, hours * 3600)


class PluginsModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: PluginsOptions | None):
        super().__init__(context)
        self._options = options
        self.latest: LatestVersions | None = None
        self.web: Any = None
        self._tasks: list[asyncio.Task[None]] = []

    @property
    def options(self) -> PluginsOptions:
        if self._options is not None:
            return self._options
        website = self.website()     # no config_plugins.yml: the settings module_MCwebsite read
        legacy = website.legacy_option if website is not None else (lambda name, default=None: default)
        return PluginsOptions(bool(legacy("plugins_check_latest", True)), int(legacy("plugins_cache_seconds", 12 * 3600)))

    def website(self) -> Any | None:
        return self.context.service("website")

    async def start(self) -> None:
        website = self.website()
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "plugin_report"):
            raise ModuleError("需要 module_MCwebsite 2.12.0-beta.1+：请先更新它（module update MCwebsite）")
        if self._options is not None:   # config_plugins.yml as the shell made it from the example: keep the old settings
            adopted = website.adopt_section(self.context, "plugins", self._options == PluginsOptions())
            if adopted is not None:
                try:
                    self._options = PluginsOptions.from_config(adopted)
                except (ValueError, TypeError) as error:
                    raise ModuleError(f"config_plugins.yml：{error}") from error
                self.context.logger.info("已把 config_MCwebsite.yml 里 plugins 的设置写进 config_plugins.yml")
        cache = self.context.data_dir / "plugin-versions.json"
        old = website.database_path.parent / "cache" / "plugin-versions.json" if website.database_path else None
        if not cache.exists() and old is not None and old.is_file():     # what module_MCwebsite looked up before
            cache.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(old, cache)
        self.latest = LatestVersions(self.context.http, cache, self.options.cache_seconds, website.own_repository)
        from .web import PluginsWeb
        self.web = PluginsWeb(self)
        self._register()
        self._tasks = [asyncio.create_task(self._keep_registered(), name="plugins-register")]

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

    def _register(self) -> None:
        website = self.website()
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)

    async def _keep_registered(self) -> None:
        """Registers the extension again after module_MCwebsite was reloaded (it then has a new website service)."""
        while True:
            await asyncio.sleep(5)
            website = self.website()
            if website is not None and self.web is not None and not website.registered(self.web):
                website.register(self.web)


def setup(context: ModuleContext) -> PluginsModule:
    raw = context.config
    if not raw:
        return PluginsModule(context, None)
    try:
        return PluginsModule(context, PluginsOptions.from_config(raw))
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_plugins.yml：{error}") from error
