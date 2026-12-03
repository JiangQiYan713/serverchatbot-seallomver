"""Shell console commands that run in the background: vpnlist, update, module."""
from __future__ import annotations

import asyncio
import os

from ..core import BotCore
from ..updates.modules import ModuleUpdateError
from ..updates.shell import LAUNCHER_ENV, SelfUpdater, UpdateError
from .base import LOGGER, RESTART_SIGNAL


def _vpnlist(core: BotCore, rescan: bool) -> None:
    monitor = core.route_monitor
    if monitor is None:
        LOGGER.info("线路自动选择未启用（network.route_selection.enabled: false）")
        return
    if rescan:
        LOGGER.info("正在重新检测线路……")

        async def scan_and_print() -> None:
            try:
                await monitor.scan()
            except Exception:
                LOGGER.exception("线路检测失败")
            for line in monitor.describe():
                LOGGER.info("%s", line)

        core.spawn(scan_and_print())
        return
    for line in monitor.describe():
        LOGGER.info("%s", line)


async def _update_check(core: BotCore, updater: SelfUpdater) -> None:
    LOGGER.info("正在检查 GitHub 上的最新版本……")
    try:
        _, lines = await updater.check()
    except Exception:
        LOGGER.exception("检查更新失败")
        return
    for line in lines:
        LOGGER.info("%s", line)
    for line in core.status_lines()[2:]:
        LOGGER.info("%s", line)


async def _update_confirm(updater: SelfUpdater, commands: "asyncio.Queue[str]") -> None:
    LOGGER.info("开始自动更新……")
    try:
        result = await updater.install_latest()
    except UpdateError as error:
        LOGGER.error("更新失败：%s", error)
        return
    except Exception:
        LOGGER.exception("更新失败，未做任何重启")
        return
    if result is None:
        LOGGER.info("已是最新版本，无需更新。")
        return
    LOGGER.info(
        "已安装 %s：更新 %d 个文件，移除 %d 个旧文件%s。",
        result.version, len(result.changed), len(result.removed),
        f"；旧文件备份在 {result.backup_dir}" if result.backup_dir else "",
    )
    if result.requirements_changed:
        LOGGER.info("依赖有变化，重启时会自动安装。")
    if not os.environ.get(LAUNCHER_ENV):
        LOGGER.warning("当前不是通过 start.bat / start.sh 启动的，请手动重启机器人以使用新版本。")
        if result.staged_launchers:
            LOGGER.warning(
                "新的启动脚本已保存为 %s，请手动替换。",
                "、".join(name + ".new" for name in result.staged_launchers),
            )
        return
    LOGGER.info("即将重启机器人……")
    commands.put_nowait(RESTART_SIGNAL)


async def _module_check(core: BotCore) -> None:
    LOGGER.info("正在检查 GitHub 上的模块发布……")
    try:
        result = await core.module_updater.check()
    except Exception as error:
        LOGGER.error("检查模块更新失败：%s", error or type(error).__name__)
        return
    LOGGER.info("模块（全部模块发布：%s）：", core.module_updater.releases_url)
    for line in result.lines:
        LOGGER.info("%s", line)
    if result.updatable:
        LOGGER.info("可更新：%s。输入 module update all 全部更新，或 module update <模块名>。",
                    "、".join(result.updatable))


async def _module_install(
    core: BotCore, names: list[str], allow_new: bool, commands: "asyncio.Queue[str]"
) -> None:
    updater = core.module_updater
    if names == ["all"]:
        try:
            names = (await updater.check()).updatable
        except Exception as error:
            LOGGER.error("检查模块更新失败：%s", error or type(error).__name__)
            return
        if not names:
            LOGGER.info("没有可更新的模块。")
            return
    changed = []
    for name in names:
        try:
            module, old, new = await updater.install(name, allow_new=allow_new)
        except ModuleUpdateError as error:
            LOGGER.error("模块 %s：%s", name, error)
            continue
        except Exception:
            LOGGER.exception("模块 %s 安装失败", name)
            continue
        changed.append(f"{module} {old + ' → ' if old else ''}{new}")
    if changed:
        LOGGER.info("已安装：%s；正在 reload 以启用……", "、".join(changed))
        commands.put_nowait("reload")


async def _stop_core(task: "asyncio.Task[None]") -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
