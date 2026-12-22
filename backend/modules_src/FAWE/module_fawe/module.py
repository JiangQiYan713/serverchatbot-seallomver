"""module_FAWE: FastAsyncWorldEdit schematic libraries on the website (upload, download, delete, 3D preview,
editing),
quotas that FAWE's own limits cannot be widened by, and security alerts for OPs / owners."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .schem import Limits
from .store import FaweStore

FEATURE = "fawe_files"          # 2.12.0-beta.9+ plugins answer fawe.*
EDIT_FEATURE = "fawe_edit"      # 2.12.0-beta.10+: fawe.registry / fawe.validate (checking edited files)
PLUGIN = "FastAsyncWorldEdit"


@dataclass(frozen=True, slots=True)
class FaweOptions:
    max_file_mb: int = 20
    max_raw_mb: int = 256
    max_volume: int = 64_000_000
    refuse_commands: bool = True      # players without OP may not upload command blocks / click commands
    uploads_per_hour: int = 30

    @property
    def limits(self) -> Limits:
        return Limits(max_file=self.max_file_mb * 1024 * 1024, max_raw=self.max_raw_mb * 1024 * 1024,
                      max_volume=self.max_volume)

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> FaweOptions:
        upload = raw.get("upload") if isinstance(raw.get("upload"), dict) else {}

        def number(key: str, default: int, low: int, high: int) -> int:
            value = upload.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"upload.{key} 必须是整数")
            return min(high, max(low, value))

        refuse = upload.get("refuse_commands", True)
        if not isinstance(refuse, bool):
            raise ValueError("upload.refuse_commands 必须是 true / false")
        # 64 MB: the most the plugin accepts per file
        return cls(number("max_file_mb", 20, 1, 64), number("max_raw_mb", 256, 16, 2048),
                   number("max_volume", 64_000_000, 1000, 1_000_000_000), refuse,
                   number("uploads_per_hour", 30, 1, 10_000))


class FaweModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: FaweOptions):
        super().__init__(context)
        self.options = options
        self.store: FaweStore | None = None
        self.web: Any = None

    async def start(self) -> None:
        if self.context.service("website") is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        self.store = FaweStore(self.context.data_dir / "fawe.db")
        from .web import FaweWeb
        self.web = FaweWeb(self)
        self._register()
        if self.minecraft() is None:
            self.context.logger.warning("没有加载 module_MCserver：网页上看不到任何服务器的结构文件。")

    async def stop(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if self.store is not None:
            self.store.close()
            self.store = None

    def _register(self) -> None:
        """(Again) after module_MCwebsite was reloaded: its service is then a new object."""
        website = self.context.service("website")
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)

    def minecraft(self) -> Any | None:
        return self.context.service("minecraft")

    def servers(self) -> list[dict[str, Any]]:
        """Connected servers whose plugin answers fawe.* and that have FAWE."""
        minecraft = self.minecraft()
        if minecraft is None:
            return []
        result = []
        for server in minecraft.servers():
            if server.get("role") == "proxy":
                continue
            integrations = server.get("integrations") or {}
            result.append({"id": server["serverId"], "name": server.get("displayName") or server["serverId"],
                           "fawe": integrations.get(PLUGIN), "worldedit": integrations.get("WorldEdit"),
                           "supported": FEATURE in (server.get("features") or []),
                           "edit": EDIT_FEATURE in (server.get("features") or [])})
        return result

    async def request(self, server: str, action: str, data: dict[str, Any], timeout: float = 15) -> dict[str, Any]:
        minecraft = self.minecraft()
        if minecraft is None:
            raise LookupError("没有加载 module_MCserver")
        try:
            return await minecraft.request(server, action, data, timeout=timeout)
        except minecraft.RequestError as error:
            raise LookupError(str(error)) from error


def setup(context: ModuleContext) -> FaweModule:
    try:
        options = FaweOptions.from_config(context.config or {})
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_FAWE.yml：{error}") from error
    return FaweModule(context, options)
