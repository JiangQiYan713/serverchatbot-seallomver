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
POLICIES = ("strip", "refuse", "allow")
# 1.2: what players without OP may not put into the world through an upload (become air)
STRIP_BLOCKS = ("minecraft:command_block", "minecraft:chain_command_block", "minecraft:repeating_command_block",
                "minecraft:structure_block", "minecraft:jigsaw", "minecraft:bedrock", "minecraft:barrier",
                "minecraft:light", "minecraft:structure_void", "minecraft:end_portal_frame", "minecraft:end_portal",
                "minecraft:end_gateway", "minecraft:reinforced_deepslate", "minecraft:budding_amethyst",
                "minecraft:spawner", "minecraft:trial_spawner", "minecraft:vault")


@dataclass(frozen=True, slots=True)
class FaweOptions:
    max_file_mb: int = 20
    max_raw_mb: int = 256
    max_volume: int = 64_000_000
    # players without OP: strip (1.2, default: command blocks, bedrock… become air, click commands are emptied,
    # the rest is saved, OPs / owners are told silently) / refuse (the whole file) / allow
    command_policy: str = "strip"
    uploads_per_hour: int = 30
    strip_blocks: frozenset[str] = frozenset(STRIP_BLOCKS)

    @property
    def refuse_commands(self) -> bool:
        return self.command_policy != "allow"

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
        policy = upload.get("command_policy", "strip" if refuse else "allow")
        if policy not in POLICIES:
            raise ValueError("upload.command_policy 必须是 strip / refuse / allow")
        strip = upload.get("strip_blocks", list(STRIP_BLOCKS))
        if not isinstance(strip, list) or not all(isinstance(b, str) and b.strip() for b in strip) or len(strip) > 500:
            raise ValueError("upload.strip_blocks 必须是方块 ID 的列表")
        blocks = frozenset(b.strip().lower() if ":" in b else f"minecraft:{b.strip().lower()}" for b in strip)
        # 64 MB: the most the plugin accepts per file
        return cls(number("max_file_mb", 20, 1, 64), number("max_raw_mb", 256, 16, 2048),
                   number("max_volume", 64_000_000, 1000, 1_000_000_000), policy,
                   number("uploads_per_hour", 30, 1, 10_000), blocks)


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
