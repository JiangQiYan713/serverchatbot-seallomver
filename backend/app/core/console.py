"""What the backend console asks the core: status, module console commands."""
from __future__ import annotations

import inspect

from .. import __version__
from .commands import LOGGER


class ConsoleBridge:
    """What the backend console asks the core: status, module console commands."""

    def status_lines(self) -> list[str]:
        lines = [f"后台 {__version__}；{self.layout.describe()}"]
        lines.append(self.matrix_status_line())
        running = [m for m in self.modules if m.state == "running"]
        lines.append(
            f"模块 {len(running)}/{len(self.modules)} 运行中："
            + ("、".join(m.source.label for m in self.modules) or "无（仅外壳）")
        )
        for loaded in running:
            try:
                lines.extend(loaded.instance.status_lines())
            except Exception:
                LOGGER.exception("模块 %s 状态输出失败", loaded.source.name)
        return lines

    def console_help(self) -> list[str]:
        return [
            f"  {spec.name}  {spec.summary}（模块 {spec.module}）"
            for spec in sorted(self.console_commands.values(), key=lambda item: item.name)
        ]

    async def run_console_command(self, command: str) -> bool:
        """Runs a module console command; False when none matches."""
        spec = self.console_commands.get(command)
        args = ""
        if spec is None:
            for name in sorted(self.console_commands, key=len, reverse=True):
                if command.startswith(name + " "):
                    spec = self.console_commands[name]
                    args = command[len(name) + 1:]
                    break
        if spec is None:
            return False
        try:
            result = spec.handler(args)
            if inspect.isawaitable(result):
                await result
        except Exception:
            LOGGER.exception("控制台命令 %s 执行失败", spec.name)
        return True
