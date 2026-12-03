import argparse
import asyncio
import logging
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from . import __version__
from .config import Settings, load_yaml
from .core import BotCore
from .configupdate import update_module_config
from .layout import CONSOLE_EXAMPLE, Layout
from .modupdate import ModuleUpdateError
from .selfupdate import LAUNCHER_ENV, RESTART_EXIT_CODE, SelfUpdater, UpdateError

LOGGER = logging.getLogger("matrix_bridge.console")
STOP_COMMANDS = {"stop", "end", "exit", "quit"}
RESTART_SIGNAL = "\x00restart"
SHELL_HELP = [
    "stop  停止机器人",
    "status  状态（后台、模块、已连接服务器与插件版本）",
    "reload  重新读取配置并重新加载全部模块（不重启进程、不重装依赖）",
    "module  查看已加载模块和未能加载的原因",
    "module check  检查 GitHub 上各模块的新版本和可安装的模块",
    "module update <模块名>|all  更新一个或全部可更新的模块（完成后自动 reload）",
    "module install <模块名>  安装新模块（完成后自动 reload）",
    "vpnlist / vpnlist scan  查看线路 / 立即重新检测",
    "update check / update confirm  检查更新 / 下载更新并重启",
    "migrate dataandconfig [confirm]  把旧版 config.yml + data/ 拆分到 DataAndConfig/",
    "help  查看本帮助",
]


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
    from .modupdate import installed_modules

    if _restored_once:
        return
    wanted = modules_to_restore(layout, [m.name for m in installed_modules(layout.module_dir)])
    if not wanted:
        return
    _restored_once = True
    # Let the first route scan finish so GitHub is reached over a working route.
    for _ in range(90):
        monitor = core.route_monitor
        if monitor is None or monitor.last_scan is not None:
            break
        await asyncio.sleep(1)
    LOGGER.warning(
        "module/ 里没有模块，但这里以前使用过 %s（1.2 起外壳安装包不再自带模块）：正在从 GitHub 自动安装……",
        "、".join(wanted),
    )
    await _module_install(core, wanted, True, commands)


async def _stop_core(task: "asyncio.Task[None]") -> None:
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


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
            from .migrate import describe_plan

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
            from .migrate import MigrationError, migrate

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
