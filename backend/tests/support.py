"""Builds a shell + modules (from modules_src/) for tests, without Matrix."""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MODULES_SRC = BACKEND / "modules_src"
for folder in sorted(MODULES_SRC.iterdir()):
    if (folder / "module.yml").is_file() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from app.core import BotCore  # noqa: E402
from app.core.layout import Layout  # noqa: E402

CORE_ATTRIBUTES = {
    "_on_matrix_text", "_on_matrix_media", "_handle_admin_command",
    "_send_command_help", "matrix_client", "main_room_id", "admin_role",
}


def build_core(settings, root: Path, module_dir: Path = MODULES_SRC) -> BotCore:
    os.environ["MATRIX_BRIDGE_MODULE_DIR"] = str(module_dir)
    try:
        layout = Layout(root, False, root / "config.yml")
        core = BotCore(settings, layout)
        if hasattr(core, "matrix_ready"):   # tests fake the Matrix client: connected (shell 2.12.0-beta.23+)
            core.matrix_ready.set()
        core.load_modules()
    finally:
        os.environ.pop("MATRIX_BRIDGE_MODULE_DIR", None)
    return core


def module(core: BotCore, name: str):
    return next(m.instance for m in core.modules if m.source.name == name)


class ServiceProxy:
    """Looks like the 0.x MatrixBridgeService: MC module attributes, with the
    Matrix entry points and client living on the shell."""

    def __init__(self, core: BotCore):
        object.__setattr__(self, "core", core)
        object.__setattr__(self, "mc", module(core, "MCserver"))
        game = module(core, "game")
        game.minecraft = core.services["minecraft"]
        game.minecraft.register_ingame_command("game", game._on_ingame)

    def __getattr__(self, name):
        if name in CORE_ATTRIBUTES:
            return getattr(self.core, name)
        if name == "_join_configured_rooms":
            async def join() -> None:
                await self.core._join_main_room()
                await self.mc._join_event_rooms()
            return join
        return getattr(self.mc, name)

    def __setattr__(self, name, value):
        if name in CORE_ATTRIBUTES:
            setattr(self.core, name, value)
        elif name == "settings":
            self.core.settings = value
            self.mc.settings = value
        else:
            setattr(self.mc, name, value)


def build_service(settings, root: Path) -> ServiceProxy:
    return ServiceProxy(build_core(settings, root))
