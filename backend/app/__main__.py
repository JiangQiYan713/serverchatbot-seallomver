import argparse
import asyncio
import logging
import os
import sys
import threading
from pathlib import Path

from . import __version__
from .config import Settings, default_config_path
from .selfupdate import LAUNCHER_ENV, RESTART_EXIT_CODE, SelfUpdater, UpdateError
from .service import MatrixBridgeService

LOGGER = logging.getLogger("matrix_bridge.console")
STOP_COMMANDS = {"stop", "end", "exit", "quit"}
RESTART_SIGNAL = "\x00restart"
HELP = (
    "可用命令：stop（停止）、status（状态与插件版本）、"
    "vpnlist（查看线路/代理端口）、vpnlist scan（立即重新检测）、"
    "update check（检查更新）、update confirm（下载更新并重启）、help（帮助）"
)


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


def _print_status(service: MatrixBridgeService) -> None:
    connected = sorted(service.servers)
    LOGGER.info(
        "版本 %s；已连接服务器 %d 台：%s",
        __version__,
        len(connected),
        ", ".join(connected) if connected else "无",
    )
    for line in service.server_version_lines():
        LOGGER.info("%s", line)


def _vpnlist(service: MatrixBridgeService, rescan: bool) -> None:
    monitor = service.route_monitor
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

        task = asyncio.create_task(scan_and_print())
        service.background_tasks.add(task)
        task.add_done_callback(service.background_tasks.discard)
        return
    for line in monitor.describe():
        LOGGER.info("%s", line)


def _spawn(service: MatrixBridgeService, coroutine) -> None:
    task = asyncio.create_task(coroutine)
    service.background_tasks.add(task)
    task.add_done_callback(service.background_tasks.discard)


async def _update_check(service: MatrixBridgeService, updater: SelfUpdater) -> None:
    LOGGER.info("正在检查 GitHub 上的最新版本……")
    try:
        _, lines = await updater.check()
    except Exception:
        LOGGER.exception("检查更新失败")
        return
    for line in lines:
        LOGGER.info("%s", line)
    version_lines = service.server_version_lines()
    if version_lines:
        LOGGER.info("已连接服务器的插件版本（插件需手动替换 jar）：")
        for line in version_lines:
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


async def _run(settings: Settings) -> int:
    service = MatrixBridgeService(settings)
    loop = asyncio.get_running_loop()
    commands: asyncio.Queue[str] = asyncio.Queue()
    if sys.stdin is not None:
        threading.Thread(
            target=_console_reader, args=(loop, commands), name="console", daemon=True
        ).start()

    service_task = asyncio.create_task(service.run(), name="bridge-service")
    updater = SelfUpdater(service.update_checker, service.http_routes, __version__)
    LOGGER.info("输入 stop 停止机器人，status 查看状态，vpnlist 查看线路，help 查看全部命令。")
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
            service_task.cancel()
            await asyncio.gather(service_task, return_exceptions=True)
            LOGGER.info("机器人已停止，启动脚本将以新版本重新启动。")
            return RESTART_EXIT_CODE
        if command in STOP_COMMANDS:
            LOGGER.info("收到 stop 命令，正在关闭……")
            service_task.cancel()
            await asyncio.gather(service_task, return_exceptions=True)
            LOGGER.info("机器人已停止。")
            return 0
        if command == "status":
            _print_status(service)
        elif command in {"vpnlist", "vpnlist scan"}:
            _vpnlist(service, rescan=command.endswith("scan"))
        elif command in {"update", "update check"}:
            _spawn(service, _update_check(service, updater))
        elif command == "update confirm":
            _spawn(service, _update_confirm(updater, commands))
        elif command == "help":
            LOGGER.info("%s", HELP)
        else:
            LOGGER.info("未知命令 %r；输入 help 查看可用命令。", command)
    service_task.result()  # re-raise a crash so the exit code is non-zero
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app", description="MatrixChatBridge 机器人后台")
    parser.add_argument(
        "--config", type=Path, default=None,
        help=f"配置文件路径（默认 {default_config_path()}）",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    try:
        settings = Settings.load(args.config)
    except (FileNotFoundError, ValueError) as error:
        logging.getLogger("matrix_bridge").error("配置错误: %s", error)
        sys.exit(2)
    LOGGER.info("MatrixChatBridge 后台 %s 启动", __version__)
    try:
        code = asyncio.run(_run(settings))
    except KeyboardInterrupt:
        LOGGER.info("已中断。")
        return
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
