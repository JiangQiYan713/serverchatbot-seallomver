"""module_MCserver: Minecraft server bridge for MatrixChatBridge."""
from __future__ import annotations

from dataclasses import replace

from app.config import Settings, deep_merge
from app.database import Database
from app.modapi import ModuleContext

from .service import MinecraftModule


def module_settings(context: ModuleContext) -> Settings:
    """Shell settings plus this module's sections (rooms, binding, health…)."""
    if context.legacy_layout:
        # 0.x layout: everything is in the one config.yml (or environment),
        # which the shell has already parsed in full.
        return context.settings
    merged = deep_merge(context.console_config, context.config)
    settings = Settings.from_mapping(merged, context.config_base)
    avatar = context.config.get("avatar")
    avatar_dir = avatar.get("directory") if isinstance(avatar, dict) else None
    return replace(
        settings,
        database_path=context.data_dir / "mcid_bind.db",
        avatar_directory=context.data_dir / str(avatar_dir or "avatar"),
    )


def setup(context: ModuleContext) -> MinecraftModule:
    settings = module_settings(context)
    return MinecraftModule(context, settings, Database(settings.database_path))
