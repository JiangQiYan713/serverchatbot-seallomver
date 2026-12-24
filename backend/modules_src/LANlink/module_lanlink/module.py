"""LANlinkModule: lanlink.db and the website extension."""
from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .store import LinkStore


class LANlinkModule(BridgeModule):
    def __init__(self, context: ModuleContext):
        super().__init__(context)
        self.store: LinkStore | None = None
        self.web: Any = None
        self._tasks: list[asyncio.Task[None]] = []

    def website(self) -> Any | None:
        return self.context.service("website")

    async def start(self) -> None:
        website = self.website()
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "sandbox_shim"):
            raise ModuleError("需要 module_MCwebsite 2.12.0-beta.1+：请先更新它（module update MCwebsite）")
        self.store = LinkStore(self.context.data_dir / "lanlink.db")
        if not self.store.migrated():
            moved = self.store.copy_legacy(website.legacy_rows("lan_links"))
            if moved:
                self.context.logger.info("已从 module_MCwebsite 搬来 %d 个“其他功能”按钮", moved)
        from .web import LinksWeb
        self.web = LinksWeb(self)
        if not website.registered(self.web):
            website.register(self.web)
        self._tasks = [asyncio.create_task(self._keep_registered(), name="lanlink-register")]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        website = self.website()
        if self.web is not None:
            if website is not None:
                website.unregister(self.web)
            await self.web.close_lan()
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


def setup(context: ModuleContext) -> LANlinkModule:
    return LANlinkModule(context)
