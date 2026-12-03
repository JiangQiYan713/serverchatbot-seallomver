"""Background checks for new shell and module releases."""
from __future__ import annotations

import asyncio

from .. import __version__
from ..updates import is_newer
from .commands import LOGGER


class UpdateWatch:
    """Background checks for new shell and module releases."""

    async def _update_watch_loop(self) -> None:
        """Re-checks GitHub every update_check.interval_hours."""
        while True:
            release = await self.update_checker.latest()
            if (
                release is not None
                and is_newer(release.tag, __version__)
                and release.tag not in self.update_notified
            ):
                self.update_notified.add(release.tag)
                LOGGER.warning(
                    "机器人后台有新版本 %s（当前 %s）：输入 update check 查看，"
                    "update confirm 自动更新并重启。",
                    release.tag, __version__,
                )
            await asyncio.sleep(self.update_checker.interval_seconds)

    async def _module_update_loop(self) -> None:
        """Checks the module releases every module_updates.interval."""
        await asyncio.sleep(30)  # let the route scan and login settle first
        while True:
            try:
                result = await self.module_updater.check()
            except Exception as error:  # network trouble must never break anything
                LOGGER.warning("检查模块更新失败：%s", error or type(error).__name__)
            else:
                fresh = [
                    name for name in result.updatable
                    if name not in self.module_updater.notified
                ]
                if fresh:
                    self.module_updater.notified.update(fresh)
                    LOGGER.warning(
                        "模块有新版本：%s。输入 module check 查看，module update all 一键更新。",
                        "、".join(fresh),
                    )
            await asyncio.sleep(self.settings.module_update_interval_seconds)
