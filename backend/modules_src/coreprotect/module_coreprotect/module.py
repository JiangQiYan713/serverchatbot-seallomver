"""CoreProtectModule: options, servers with CoreProtect and requests to their plugin."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

PLUGIN = "CoreProtect"
FEATURE = "coreprotect"
FEATURE_KINDS = "coreprotect_kinds"


@dataclass(frozen=True, slots=True)
class CoreProtectOptions:
    max_change_days: int = 30
    max_radius: int = 200

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> CoreProtectOptions:
        def number(key: str, default: int, low: int, high: int) -> int:
            value = raw.get(key, default)
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise ValueError(f"{key} 必须是 {low}–{high} 的整数")
            return value
        return cls(max_change_days=number("max_change_days", 30, 1, 3650), max_radius=number("max_radius", 200, 1, 500))


class CoreProtectModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: CoreProtectOptions):
        super().__init__(context)
        self.options = options
        self.web: Any = None

    async def start(self) -> None:
        if self.context.service("website") is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        from .web import CoreProtectWeb
        self.web = CoreProtectWeb(self)
        self._register()
        if self.minecraft() is None:
            self.context.logger.warning("没有加载 module_MCserver：网页上看不到任何服务器的 CoreProtect。")

    async def stop(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None:
            website.unregister(self.web)

    def _register(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)

    def minecraft(self) -> Any | None:
        return self.context.service("minecraft")

    def servers(self) -> list[dict[str, Any]]:
        minecraft = self.minecraft()
        if minecraft is None:
            return []
        result = []
        for server in minecraft.servers():
            if server.get("role") == "proxy":
                continue
            result.append({"id": server["serverId"], "name": server.get("displayName") or server["serverId"],
                           "coreprotect": (server.get("integrations") or {}).get(PLUGIN),
                           "supported": FEATURE in (server.get("features") or []),
                           # 2.12.0-beta.16 plugin: every kind of record (chat, command, container …)
                           "kinds": FEATURE_KINDS in (server.get("features") or [])})
        return result

    async def request(self, server: str, action: str, data: dict[str, Any], timeout: float = 30) -> dict[str, Any]:
        minecraft = self.minecraft()
        if minecraft is None:
            raise LookupError("没有加载 module_MCserver")
        try:
            return await minecraft.request(server, action, data, timeout=timeout)
        except minecraft.RequestError as error:
            raise LookupError(str(error)) from error


def setup(context: ModuleContext) -> CoreProtectModule:
    try:
        options = CoreProtectOptions.from_config(context.config or {})
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_coreprotect.yml：{error}") from error
    return CoreProtectModule(context, options)
