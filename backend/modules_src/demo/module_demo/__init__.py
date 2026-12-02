"""module_demo: a do-nothing example of the module interface.

Read config_demo.yml for the full guide. With ``enabled: false`` (the
default) this module registers nothing at all.
"""
from __future__ import annotations

import asyncio
import json
import time

from app.modapi import BridgeModule, CommandRequest, ModuleContext


class DemoModule(BridgeModule):
    def __init__(self, context: ModuleContext):
        super().__init__(context)
        self.greeting = str(context.config.get("greeting", "你好"))
        self.heartbeat = int(context.config.get("heartbeat_seconds", 0) or 0)
        self.started_at = 0.0
        self.calls = 0
        # Registration only happens here, inside setup().
        context.command("demo", self._on_demo)
        context.console_command("demo", self._on_console, "示例模块状态")

    async def start(self) -> None:
        self.started_at = time.monotonic()
        state = self.context.data_dir / "state.json"
        if state.is_file():
            self.calls = int(json.loads(state.read_text(encoding="utf-8")).get("calls", 0))
        if self.heartbeat > 0:
            self.context.spawn(self._heartbeat())
        self.context.logger.info("示例模块已启动；Minecraft 模块%s", (
            "可用" if self.context.service("minecraft") is not None else "未安装"
        ))

    async def stop(self) -> None:
        self._save()

    def help_lines(self, role: str | None) -> list[str]:
        return ["#demo [echo <文字>]  示例模块"]

    def status_lines(self) -> list[str]:
        return [f"示例模块：已响应 #demo {self.calls} 次"]

    async def _on_demo(self, request: CommandRequest) -> None:
        self.calls += 1
        self._save()
        argv = request.argv
        if argv[:1] == ["echo"] and len(argv) > 1:
            await self.context.send_user_notice(request.sender, " ".join(argv[1:]))
            return
        role = self.context.admin_role(request.room, request.sender)
        await self.context.send_user_notice(
            request.sender,
            f"{self.greeting}！你的管理角色：{role or '无'}；本模块已响应 {self.calls} 次。",
        )

    def _on_console(self, args: str) -> None:
        uptime = int(time.monotonic() - self.started_at) if self.started_at else 0
        self.context.logger.info("示例模块运行 %d 秒，#demo 共 %d 次", uptime, self.calls)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self.heartbeat)
            self.context.logger.info("示例模块心跳")

    def _save(self) -> None:
        self.context.data_dir.mkdir(parents=True, exist_ok=True)
        (self.context.data_dir / "state.json").write_text(
            json.dumps({"calls": self.calls}), encoding="utf-8"
        )


class DisabledModule(BridgeModule):
    """What setup() returns while enabled is false: registers nothing."""


def setup(context: ModuleContext) -> BridgeModule:
    if context.config.get("enabled") is not True:
        return DisabledModule(context)
    return DemoModule(context)
