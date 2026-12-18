"""Loading, conflict checks, starting and stopping modules."""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from typing import Any

from .. import __version__
from ..config import load_yaml
from ..config.upgrade import update_module_config
from ..modapi import (
    BridgeModule,
    ModuleContext,
    ModuleError,
)
from ..modules.loader import DISABLED_PREFIX, ModuleSource, disabled, discover, forget_paths, import_package
from .commands import LOGGER, SHELL_COMMANDS, SHELL_CONSOLE_WORDS


@dataclass(slots=True)
class LoadedModule:
    source: ModuleSource
    context: ModuleContext
    instance: BridgeModule | None = None
    state: str = "loaded"          # loaded / running / failed
    error: str = ""
    commands: list[str] = field(default_factory=list)


class ModuleHost:
    """Loading, conflict checks, starting and stopping modules."""

    def load_modules(self) -> None:
        """Imports every module and collects what it registers. A module
        whose commands clash with the shell or an earlier module is refused
        as a whole, so nothing is half-registered."""
        sources, problems = discover(self.layout.module_dir)
        self.module_problems = list(problems)
        for problem in problems:
            LOGGER.error("模块未加载：%s", problem)
        self.disabled_modules = disabled(self.layout.module_dir)
        for entry in self.disabled_modules:
            LOGGER.warning(
                "模块未启用：%s（%s %s）——名称以 %s 开头。要启用，去掉文件名开头的 %s 后输入 reload。",
                entry["origin"], entry["name"], entry["version"], DISABLED_PREFIX, DISABLED_PREFIX,
            )
        for source in sources:
            try:
                context = self._module_context(source)
                package = import_package(source)
                setup = getattr(package, "setup", None)
                if not callable(setup):
                    raise ModuleError(f"{source.package} 没有 setup(context) 函数")
                instance = setup(context)
                if not isinstance(instance, BridgeModule):
                    raise ModuleError("setup(context) 必须返回 BridgeModule")
                conflicts = self._conflicts(context)
                if conflicts:
                    raise ModuleError("命令冲突，整个模块未加载：" + "；".join(conflicts))
            except ModuleError as error:
                self._module_failed(source, str(error))
                continue
            except Exception as error:
                LOGGER.exception("模块 %s 初始化失败", source.label)
                self._module_failed(source, f"{type(error).__name__}: {error}")
                continue
            loaded = LoadedModule(source, context, instance)
            self._commit(loaded)
            self.modules.append(loaded)
            LOGGER.info(
                "已加载模块 %s（%s）%s",
                source.label,
                source.origin.name,
                f"：{source.description}" if source.description else "",
            )
        if not self.modules:
            LOGGER.warning(
                "module 目录中没有可用模块，机器人只作为外壳运行（登录、房间、管理员、线路检测）。"
                "输入 module check 查看可安装的模块，module install <模块名> 安装（如 module install MCserver）。"
            )

    def _module_failed(self, source: ModuleSource, error: str) -> None:
        message = f"{source.origin.name}（{source.label}）：{error}"
        self.module_problems.append(message)
        LOGGER.error("模块未加载：%s", message)

    def _module_context(self, source: ModuleSource) -> ModuleContext:
        name = source.name
        data_dir = self.layout.module_data(name)
        config: dict[str, Any] = {}
        config_path = None
        if not self.layout.split and source.manifest.get("legacy_config") == "shell":
            # 0.x layout: this module's settings are in the single config.yml.
            config_path = self.layout.legacy_config if self.layout.legacy_config.is_file() else None
        else:
            config_path = self.layout.module_config(name)
            example_name = str(source.manifest.get("config_example", "") or "")
            example = source.root / example_name if example_name else None
            if not config_path.is_file() and example is not None and example.is_file():
                if self.layout.split:
                    config_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(example, config_path)
                    LOGGER.info("已为模块 %s 创建默认配置 %s", name, config_path)
                else:
                    config_path = example  # read-only defaults until migration
            elif (
                self.layout.split
                and config_path.is_file()
                and example is not None
                and example.is_file()
            ):
                try:
                    update_module_config(config_path, example, self.layout.data_and_config)
                except Exception as error:
                    LOGGER.error("模块 %s 的配置自动升级失败，继续使用原配置：%s", name, error)
            if not config_path.is_file():
                config_path = None
        if config_path is not None:
            config = load_yaml(config_path)
        return ModuleContext(
            self, name, source.version, config, config_path, data_dir, source.manifest
        )

    def _conflicts(self, context: ModuleContext) -> list[str]:
        problems: list[str] = []
        seen: set[str] = set()
        for spec in context.registrations.commands:
            for name in spec.names():
                if not name or any(char.isspace() for char in name):
                    problems.append(f"命令名 {name!r} 无效")
                elif name in SHELL_COMMANDS:
                    problems.append(f"#{name} 是外壳命令")
                elif name in self.commands:
                    problems.append(f"#{name} 已由模块 {self.commands[name].module} 注册")
                elif name in seen:
                    problems.append(f"#{name} 在本模块中重复注册")
                seen.add(name)
        seen_console: set[str] = set()
        for spec in context.registrations.console_commands:
            first = spec.name.split(" ", 1)[0] if spec.name else ""
            if not first:
                problems.append("控制台命令名不能为空")
            elif first in SHELL_CONSOLE_WORDS:
                problems.append(f"控制台命令 {spec.name} 与外壳命令 {first} 冲突")
            elif spec.name in self.console_commands:
                problems.append(
                    f"控制台命令 {spec.name} 已由模块 {self.console_commands[spec.name].module} 注册"
                )
            elif spec.name in seen_console:
                problems.append(f"控制台命令 {spec.name} 在本模块中重复注册")
            seen_console.add(spec.name)
        for path in context.registrations.websockets:
            if path in self.ws_routes:
                problems.append(f"WebSocket 路径 {path} 已被其他模块占用")
        for service in context.registrations.services:
            if service in self.services:
                problems.append(f"共享服务名 {service} 已被其他模块占用")
        return problems

    def _commit(self, loaded: LoadedModule) -> None:
        registrations = loaded.context.registrations
        for spec in registrations.commands:
            for name in spec.names():
                self.commands[name] = spec
            loaded.commands.append(spec.name)
        for spec in registrations.console_commands:
            self.console_commands[spec.name] = spec
        self.ws_routes.update(registrations.websockets)
        self.message_hooks.extend(registrations.message_hooks)
        self.media_hooks.extend(registrations.media_hooks)
        self.services.update(registrations.services)

    def _withdraw(self, loaded: LoadedModule) -> None:
        registrations = loaded.context.registrations
        for spec in registrations.commands:
            for name in spec.names():
                if self.commands.get(name) is spec:
                    del self.commands[name]
        for spec in registrations.console_commands:
            if self.console_commands.get(spec.name) is spec:
                del self.console_commands[spec.name]
        for path, handler in registrations.websockets.items():
            if self.ws_routes.get(path) is handler:
                del self.ws_routes[path]
        self.message_hooks = [h for h in self.message_hooks if h not in registrations.message_hooks]
        self.media_hooks = [h for h in self.media_hooks if h not in registrations.media_hooks]
        for service, value in registrations.services.items():
            if self.services.get(service) is value:
                del self.services[service]

    async def _start_modules(self) -> None:
        for loaded in self.modules:
            if loaded.instance is None:
                continue
            try:
                await loaded.instance.start()
                loaded.state = "running"
            except Exception as error:
                LOGGER.exception("模块 %s 启动失败，已停用", loaded.source.label)
                loaded.state = "failed"
                loaded.error = f"{type(error).__name__}: {error}"
                self._withdraw(loaded)

    async def _stop_modules(self) -> None:
        for loaded in reversed(self.modules):
            if loaded.instance is None or loaded.state != "running":
                continue
            try:
                await loaded.instance.stop()
            except Exception:
                LOGGER.exception("模块 %s 停止时出错", loaded.source.label)
            loaded.state = "stopped"
        forget_paths([loaded.source for loaded in self.modules])

    def module_summary_lines(self) -> list[str]:
        lines = [f"🧩 已加载模块（后台 {__version__}）"]
        if not self.modules:
            lines.append("• 无（仅外壳）")
        for loaded in self.modules:
            state = {"running": "运行中", "failed": "启动失败", "loaded": "未启动", "stopped": "已停止"}.get(
                loaded.state, loaded.state
            )
            commands = "、".join(f"#{name}" for name in loaded.commands) or "无"
            line = f"• {loaded.source.label}（{state}）命令：{commands}"
            if loaded.error:
                line += f"；错误：{loaded.error}"
            lines.append(line)
        for problem in self.module_problems:
            lines.append(f"• 未加载：{problem}")
        disabled_list = getattr(self, "disabled_modules", [])
        if disabled_list:
            lines.append(f"⏸ 未启用列表（名称以 {DISABLED_PREFIX} 开头，去掉后 reload 启用）")
            for entry in disabled_list:
                lines.append(f"• {entry['origin']}（{entry['name']} {entry['version']}）")
        return lines
