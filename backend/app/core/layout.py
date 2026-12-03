"""Where configuration and data live.

Two layouts exist:

* **split** (1.0+): ``DataAndConfig/config_console.yml`` for the shell,
  ``DataAndConfig/config_<module>.yml`` per module, and
  ``DataAndConfig/data_console`` / ``DataAndConfig/data_<module>`` for data.
* **legacy** (0.x): one ``config.yml`` next to ``start.bat`` and ``data/``.
  Still fully supported; ``migrate dataandconfig confirm`` converts it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DATA_AND_CONFIG = "DataAndConfig"
CONSOLE_CONFIG = "config_console.yml"
CONSOLE_EXAMPLE = "config_console.example.yml"
MODULE_DIR = "module"
# Module data in the legacy layout: data/<module>/ (moved by the migration).
LEGACY_DATA = "data"


def backend_root() -> Path:
    # backend/app/layout.py -> backend/
    return Path(__file__).resolve().parents[2]  # app/<package>/<file>.py -> backend/


@dataclass(frozen=True, slots=True)
class Layout:
    root: Path
    split: bool
    # Legacy only: the single config.yml (may not exist for env-var setups).
    legacy_config: Path

    @classmethod
    def detect(cls, root: Path | None = None, explicit_config: Path | None = None) -> "Layout":
        root = (root or backend_root()).resolve()
        env_config = os.getenv("MATRIX_BRIDGE_CONFIG")
        legacy = explicit_config or (Path(env_config) if env_config else root / "config.yml")
        split = (root / DATA_AND_CONFIG / CONSOLE_CONFIG).is_file()
        if explicit_config is not None and explicit_config.resolve() != (root / "config.yml").resolve():
            # An explicit non-default config file always means "this one file".
            split = False
        return cls(root, split, legacy)

    @property
    def data_and_config(self) -> Path:
        return self.root / DATA_AND_CONFIG

    @property
    def console_config(self) -> Path:
        return self.data_and_config / CONSOLE_CONFIG if self.split else self.legacy_config

    @property
    def console_data(self) -> Path:
        return self.data_and_config / "data_console"

    @property
    def module_dir(self) -> Path:
        override = os.getenv("MATRIX_BRIDGE_MODULE_DIR")
        return Path(override) if override else self.root / MODULE_DIR

    def module_config(self, name: str) -> Path:
        if self.split:
            return self.data_and_config / f"config_{name}.yml"
        return self.root / f"config_{name}.yml"

    def module_data(self, name: str) -> Path:
        if self.split:
            return self.data_and_config / f"data_{name}"
        return self.root / LEGACY_DATA / name

    def describe(self) -> str:
        if self.split:
            return f"配置与数据目录：{self.data_and_config}"
        return (
            f"旧版单文件配置：{self.legacy_config}（输入 migrate dataandconfig "
            "查看如何拆分到 DataAndConfig/）"
        )
