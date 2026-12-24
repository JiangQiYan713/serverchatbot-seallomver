"""ExportModule: options, export.db, the job queue and the website extension."""
from __future__ import annotations

import asyncio
import contextlib
import shutil
from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .queue import ExportQueue
from .store import ExportStore


@dataclass(frozen=True, slots=True)
class ExportOptions:
    enabled: bool = True
    cooldown_seconds: int = 600
    keep_seconds: int = 6 * 3600
    max_parallel: int = 1
    step_delay: float = 0.3

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> ExportOptions:
        def number(key: str, default: int, low: int, high: int) -> int:
            value = raw.get(key, default)
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f"{key} 必须是 {low}–{high} 的整数")
            return value
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("enabled 必须是 true 或 false")
        return cls(enabled, number("cooldown_minutes", 10, 0, 7 * 24 * 60) * 60, number("keep_hours", 6, 1, 24 * 30) * 3600,
                   number("max_parallel", 1, 1, 4), number("step_delay_ms", 300, 0, 10_000) / 1000)


class ExportModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: ExportOptions | None):
        super().__init__(context)
        self._options = options
        self.store: ExportStore | None = None
        self.queue: ExportQueue | None = None
        self.web: Any = None
        self._tasks: list[asyncio.Task[None]] = []
        self._purge_task: asyncio.Task[None] | None = None

    @property
    def options(self) -> ExportOptions:
        if self._options is not None:
            return self._options
        website = self.website()     # no config_export.yml: config_MCwebsite.yml's export section
        legacy = website.legacy_option if website is not None else (lambda name, default=None: default)
        return ExportOptions(bool(legacy("export_enabled", True)), int(legacy("export_cooldown_seconds", 600)),
                             int(legacy("export_keep_seconds", 6 * 3600)), int(legacy("export_parallel", 1)),
                             float(legacy("export_step_delay", 0.3)))

    def website(self) -> Any | None:
        return self.context.service("website")

    async def start(self) -> None:
        website = self.website()
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "account_data"):
            raise ModuleError("需要 module_MCwebsite 2.12.0-beta.1+：请先更新它（module update MCwebsite）")
        if self._options is not None:   # config_export.yml as the shell made it from the example: keep the old settings
            adopted = website.adopt_section(self.context, "export", self._options == ExportOptions())
            if adopted is not None:
                try:
                    self._options = ExportOptions.from_config(adopted)
                except (ValueError, TypeError) as error:
                    raise ModuleError(f"config_export.yml：{error}") from error
                self.context.logger.info("已把 config_MCwebsite.yml 里 export 的设置写进 config_export.yml")
        if self.options.enabled:
            try:
                import pyzipper  # noqa: F401
            except ImportError as error:
                raise ModuleError("缺少 Python 依赖 pyzipper（加密 zip）；请更新后台（requirements.txt）后重启，"
                                  "或在 config_export.yml 里设 enabled: false") from error
        self.store = ExportStore(self.context.data_dir / "export.db")
        folder = self.context.data_dir / "packages"
        self._migrate(website, folder)
        self.queue = ExportQueue(self, folder)
        self.queue.start()
        from .web import ExportWeb
        self.web = ExportWeb(self)
        if not website.registered(self.web):
            website.register(self.web)
        self._purge_task = asyncio.create_task(self._purge_loop(), name="export-purge")
        self._tasks = [asyncio.create_task(self._keep_registered(), name="export-register")]

    def _migrate(self, website: Any, folder: Any) -> None:
        """Once: module_MCwebsite's export_jobs and its finished packages (website data folder exports/)."""
        if self.store.migrated():
            return
        rows = website.legacy_rows("export_jobs")
        old = website.database_path.parent / "exports" if website.database_path else None
        folder.mkdir(parents=True, exist_ok=True)
        moved = 0
        for row in rows:
            name = str(row.get("file") or "")
            if old is None or not name or "/" in name or "\\" in name:
                continue
            source = old / name
            if source.is_file() and not (folder / name).exists():
                with contextlib.suppress(OSError):
                    shutil.move(str(source), folder / name)
                    moved += 1
        self.store.copy_legacy(rows)
        if rows:
            self.context.logger.info("已从 module_MCwebsite 搬来 %d 条数据导出记录（%d 个数据包）", len(rows), moved)

    async def _purge_loop(self) -> None:
        while True:
            await asyncio.sleep(600)
            if self.queue is not None:
                removed = self.queue.purge()
                if removed:
                    self.context.logger.info("已删除 %d 个过期的数据导出包", removed)

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        if self._purge_task is not None:
            self._purge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._purge_task
            self._purge_task = None
        website = self.website()
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if self.queue is not None:
            await self.queue.stop()
        if self.store is not None:
            self.store.close()
            self.store = None

    async def _keep_registered(self) -> None:
        """Registers the extension again after module_MCwebsite was reloaded (it then has a new website service)."""
        while True:
            await asyncio.sleep(5)
            website = self.website()
            if website is not None and self.web is not None and not website.registered(self.web):
                website.register(self.web)


def setup(context: ModuleContext) -> ExportModule:
    raw = context.config
    if not raw:
        return ExportModule(context, None)
    try:
        return ExportModule(context, ExportOptions.from_config(raw))
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_export.yml：{error}") from error
