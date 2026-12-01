import argparse
import asyncio
import logging
import sys
import threading
from pathlib import Path

from . import __version__
from .config import Settings, default_config_path
from .service import MatrixBridgeService

LOGGER = logging.getLogger("matrix_bridge.console")
STOP_COMMANDS = {"stop", "end", "exit", "quit"}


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


async def _run(settings: Settings) -> None:
    service = MatrixBridgeService(settings)
    loop = asyncio.get_running_loop()
    commands: asyncio.Queue[str] = asyncio.Queue()
    if sys.stdin is not None:
        threading.Thread(
            target=_console_reader, args=(loop, commands), name="console", daemon=True
        ).start()

    service_task = asyncio.create_task(service.run(), name="bridge-service")
    LOGGER.info("输入 stop 停止机器人，status 查看状态，vpnlist 查看线路，help 查看全部命令。")
    while not service_task.done():
        command_task = asyncio.create_task(commands.get())
        done, _ = await asyncio.wait(
            {service_task, command_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if command_task not in done:
            command_task.cancel()
            break
        command = command_task.result().casefold()
        if not command:
            continue
        if command in STOP_COMMANDS:
            LOGGER.info("收到 stop 命令，正在关闭……")
            service_task.cancel()
            await asyncio.gather(service_task, return_exceptions=True)
            LOGGER.info("机器人已停止。")
            return
        if command == "status":
            _print_status(service)
        elif command in {"vpnlist", "vpnlist scan"}:
            _vpnlist(service, rescan=command.endswith("scan"))
        elif command == "help":
            LOGGER.info(
                "可用命令：stop（停止）、status（状态）、"
                "vpnlist（查看线路/代理端口）、vpnlist scan（立即重新检测）、help（帮助）"
            )
        else:
            LOGGER.info("未知命令 %r；输入 help 查看可用命令。", command)
    service_task.result()  # re-raise a crash so the exit code is non-zero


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
        asyncio.run(_run(settings))
    except KeyboardInterrupt:
        LOGGER.info("已中断。")


if __name__ == "__main__":
    main()
