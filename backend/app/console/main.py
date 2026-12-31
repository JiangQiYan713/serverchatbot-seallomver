"""The console loop: one BotCore per session; stop / restart / reload / migrate."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
from pathlib import Path
from typing import Any

from .. import __version__
from ..config import Settings
from ..core import BotCore
from ..core.layout import Layout
from ..updates.shell import RESTART_EXIT_CODE, SelfUpdater
from .base import LOGGER, RESTART_SIGNAL, SHELL_HELP, STOP_COMMANDS
from .commands import (
    _module_check,
    _module_install,
    _stop_core,
    _update_check,
    _update_confirm,
    _vpnlist,
)
from .startup import (
    _console_reader,
    _restore_modules,
    create_first_config,
    load_settings,
)


async def _session(
    layout: Layout, settings: Settings, raw: dict[str, Any],
    commands: "asyncio.Queue[str]",
) -> tuple[str, Any]:
    """Runs one BotCore until stop / restart / reload / migrate."""
    core = BotCore(settings, layout, console_raw=raw)
    service_task = asyncio.create_task(core.run(), name="bridge-core")
    updater = SelfUpdater(core.update_checker, core.http_routes, __version__)
    core.spawn(_restore_modules(core, layout, commands))
    while not service_task.done():
        command_task = asyncio.create_task(commands.get())
        done, _ = await asyncio.wait(
            {service_task, command_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if command_task not in done:
            command_task.cancel()
            break
        command = " ".join(command_task.result().casefold().split())
        if not command:
            continue
        if command == RESTART_SIGNAL:
            await _stop_core(service_task)
            LOGGER.info("机器人已停止，启动脚本将以新版本重新启动。")
            return "restart", None
        if command in STOP_COMMANDS:
            LOGGER.info("收到 stop 命令，正在关闭……")
            await _stop_core(service_task)
            LOGGER.info("机器人已停止。")
            return "stop", None
        if command == "reload":
            try:
                new_layout = Layout.detect(layout.root, None if layout.split else layout.legacy_config)
                new_settings, new_raw = load_settings(new_layout)
            except (FileNotFoundError, ValueError) as error:
                LOGGER.error("配置有误，未重载（继续使用当前配置）：%s", error)
                continue
            LOGGER.info("正在重载配置和模块……")
            await _stop_core(service_task)
            return "reload", (new_layout, new_settings, new_raw)
        if command.startswith("migrate"):
            args = command.split()[1:]
            if args[:1] != ["dataandconfig"]:
                LOGGER.info("用法：migrate dataandconfig [confirm]")
                continue
            from ..core.migrate import describe_plan

            if args[1:] != ["confirm"]:
                for line in describe_plan(layout):
                    LOGGER.info("%s", line)
                continue
            if layout.split:
                LOGGER.info("已经是 DataAndConfig 布局，无需迁移。")
                continue
            LOGGER.info("正在停止机器人以迁移配置和数据……")
            await _stop_core(service_task)
            return "migrate", None
        if command == "status":
            for line in core.status_lines():
                LOGGER.info("%s", line)
        elif command == "matrix retry":
            if not core.retry_matrix_now():
                LOGGER.info("%s", core.matrix_status_line())
        elif command == "module":
            for line in core.module_summary_lines():
                LOGGER.info("%s", line)
        elif command == "module check":
            core.spawn(_module_check(core))
        elif command.startswith(("module update", "module install")):
            words = command.split()
            if len(words) < 3:
                LOGGER.info("用法：module update <模块名>|all，module install <模块名>")
                continue
            core.spawn(_module_install(core, words[2:], words[1] == "install", commands))
        elif command in {"vpnlist", "vpnlist scan"}:
            _vpnlist(core, rescan=command.endswith("scan"))
        elif command in {"update", "update check"}:
            core.spawn(_update_check(core, updater))
        elif command == "update confirm":
            core.spawn(_update_confirm(updater, commands))
        elif command == "help":
            LOGGER.info("可用命令：")
            for line in SHELL_HELP:
                LOGGER.info("  %s", line)
            module_lines = core.console_help()
            if module_lines:
                LOGGER.info("模块命令：")
                for line in module_lines:
                    LOGGER.info("%s", line)
        elif not await core.run_console_command(command):
            LOGGER.info("未知命令 %r；输入 help 查看可用命令。", command)
    service_task.result()  # re-raise a crash so the exit code is non-zero
    return "stop", None


async def _run(layout: Layout, settings: Settings, raw: dict[str, Any]) -> int:
    loop = asyncio.get_running_loop()
    commands: asyncio.Queue[str] = asyncio.Queue()
    if sys.stdin is not None:
        threading.Thread(
            target=_console_reader, args=(loop, commands), name="console", daemon=True
        ).start()
    LOGGER.info("输入 stop 停止机器人，status 查看状态，reload 重载，help 查看全部命令。")
    LOGGER.info("%s", layout.describe())
    while True:
        outcome, data = await _session(layout, settings, raw, commands)
        if outcome == "stop":
            return 0
        if outcome == "restart":
            return RESTART_EXIT_CODE
        if outcome == "reload":
            layout, settings, raw = data
            LOGGER.info("%s", layout.describe())
            continue
        if outcome == "migrate":
            from ..core.migrate import MigrationError, migrate

            try:
                result = await asyncio.to_thread(migrate, layout)
            except MigrationError as error:
                LOGGER.error("迁移失败，已恢复原状并以旧布局继续运行：%s", error)
                continue
            for line in result:
                LOGGER.info("%s", line)
            try:
                layout = Layout.detect(layout.root)
                settings, raw = load_settings(layout)
            except (FileNotFoundError, ValueError) as error:
                LOGGER.error("迁移后的配置无法读取：%s；请检查 DataAndConfig/ 后重启。", error)
                return 2
            LOGGER.info("迁移完成，正在以新布局重新启动……")
            continue


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app", description="MatrixChatBridge 机器人后台")
    parser.add_argument(
        "--config", type=Path, default=None,
        help="旧版单文件配置路径（默认：DataAndConfig/config_console.yml，其次 config.yml）",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    layout = Layout.detect(explicit_config=args.config)
    if create_first_config(layout):
        sys.exit(1)
    try:
        settings, raw = load_settings(layout)
    except (FileNotFoundError, ValueError) as error:
        logging.getLogger("matrix_bridge").error("配置错误: %s", error)
        sys.exit(2)
    LOGGER.info("MatrixChatBridge 后台 %s 启动", __version__)
    try:
        code = asyncio.run(_run(layout, settings, raw))
    except KeyboardInterrupt:
        LOGGER.info("已中断。")
        return
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
