"""Before and right after a start: stdin reader, settings, first config, restoring modules after an upgrade."""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
from typing import Any

from ..config import Settings, load_yaml
from ..config.upgrade import update_module_config
from ..core import BotCore
from ..core.layout import CONSOLE_EXAMPLE, Layout
from .base import LOGGER
from .commands import _module_install


def _console_reader(loop: asyncio.AbstractEventLoop, queue: "asyncio.Queue[str]") -> None:
    """Reads console lines (keyboard or MCSManager's stdin pipe) in a thread.

    Windows' default event loop cannot read stdin asynchronously, so a daemon
    thread hands each line to the loop instead.
    """
    try:
        for line in sys.stdin:
            loop.call_soon_threadsafe(queue.put_nowait, line.strip())
    except (OSError, ValueError):
        pass  # no usable stdin (service manager, Docker without -i)


def load_settings(layout: Layout) -> tuple[Settings, dict[str, Any]]:
    """Shell settings and the raw console config they came from."""
    if layout.split:
        example = layout.root / CONSOLE_EXAMPLE
        if example.is_file():
            try:
                update_module_config(layout.console_config, example, layout.data_and_config)
            except Exception as error:
                LOGGER.error("config_console.yml 自动升级失败，继续使用原配置：%s", error)
        raw = load_yaml(layout.console_config)
        return Settings.from_mapping(raw, layout.console_config.parent), raw
    if layout.legacy_config.is_file():
        raw = load_yaml(layout.legacy_config)
        return Settings.from_mapping(raw, layout.legacy_config.resolve().parent), raw
    return Settings.load(layout.legacy_config), {}


def create_first_config(layout: Layout) -> bool:
    """Fresh install: writes DataAndConfig/config_console.yml. True if written."""
    if layout.split or layout.legacy_config.is_file() or os.getenv("MATRIX_URL"):
        return False
    example = layout.root / CONSOLE_EXAMPLE
    if not example.is_file():
        return False
    target = layout.data_and_config / "config_console.yml"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(example, target)
    try:
        target.chmod(0o600)
    except OSError:
        pass
    LOGGER.info("已创建 %s：请填写 Matrix 服务器、机器人账号、密码和主房间后再次启动。", target)
    return True


def modules_to_restore(layout: Layout, installed: list[str]) -> list[str]:
    """Modules an upgraded install used before but no longer has in module/.

    Up to 1.1 the shell zip carried the modules; from 1.2 it carries none.
    A 0.x install (legacy config.yml) or a 1.x install whose module/ went
    missing would otherwise lose the Minecraft bridge on update."""
    if installed:
        return []
    # 0.x: one config.yml (or Docker environment variables) held everything.
    legacy = not layout.split and (layout.legacy_config.is_file() or bool(os.getenv("MATRIX_URL")))
    return [
        name for name in ("MCserver", "game")
        if legacy or layout.module_config(name).is_file()
    ]


_restored_once = False


async def _restore_modules(core: BotCore, layout: Layout, commands: "asyncio.Queue[str]") -> None:
    global _restored_once
    from ..updates.modules import installed_modules

    if _restored_once:
        return
    wanted = modules_to_restore(layout, [m.name for m in installed_modules(layout.module_dir)])
    if not wanted:
        return
    _restored_once = True
    # Let the first route scan finish so GitHub is reached over a working route.
    for _ in range(90):
        monitor = getattr(core, "route_monitor", None)
        if monitor is None or monitor.last_scan is not None:
            break
        await asyncio.sleep(1)
    LOGGER.warning(
        "module/ 里没有模块，但这里以前使用过 %s（1.2 起外壳安装包不再自带模块）：正在从 GitHub 自动安装……",
        "、".join(wanted),
    )
    await _module_install(core, wanted, True, commands)
