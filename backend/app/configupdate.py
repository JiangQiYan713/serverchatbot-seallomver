"""Brings a module's config_<name>.yml up to its example's config_version.

The old file is backed up to DataAndConfig/config-backups/ first. Missing
keys are taken from the example; the user's values are never changed.

When every missing key belongs to a top-level section that is missing as a
whole, those sections are appended to the user's file verbatim from the
example (comments included) and the rest of the file is left as it was.
Otherwise the merged config is written out again; comments then live only in
the example file and the backup.
"""
from __future__ import annotations

import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import load_yaml

LOGGER = logging.getLogger("matrix_bridge.config")
VERSION_KEY = "config_version"
BACKUP_DIR = "config-backups"
_VERSION_LINE = re.compile(rf"^{VERSION_KEY}\s*:.*$", re.MULTILINE)


def config_version(data: dict[str, Any]) -> int:
    try:
        return int(data.get(VERSION_KEY, 1))
    except (TypeError, ValueError):
        return 1


def missing_paths(user: Any, defaults: Any, prefix: str = "") -> list[str]:
    """Dotted paths present in ``defaults`` but not in ``user``."""
    if not isinstance(defaults, dict) or not isinstance(user, dict):
        return []
    result: list[str] = []
    for key, value in defaults.items():
        path = f"{prefix}{key}"
        if key not in user:
            result.append(path)
        else:
            result.extend(missing_paths(user[key], value, path + "."))
    return result


def fill_missing(user: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    result = dict(user)
    for key, value in defaults.items():
        if key not in result:
            result[key] = value
        elif isinstance(value, dict) and isinstance(result[key], dict):
            result[key] = fill_missing(result[key], value)
    return result


def section_block(text: str, key: str) -> str | None:
    """The top-level ``key:`` block of a YAML text, with the comment lines
    right above it, or None."""
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        if re.match(rf"^{re.escape(key)}\s*:", line):
            start = index
            break
    if start is None:
        return None
    end = start + 1
    while end < len(lines):
        line = lines[end]
        if line and not line[0].isspace() and not line.startswith("#"):
            break
        end += 1
    # Trailing comments belong to the next section.
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1
    first = start
    while first > 0 and lines[first - 1].startswith("#"):
        first -= 1
    return "\n".join(lines[first:end])


def update_module_config(path: Path, example: Path, backup_root: Path) -> list[str]:
    """Returns the added key paths ([] when nothing changed)."""
    example_text = example.read_text(encoding="utf-8")
    defaults = load_yaml(example)
    target = config_version(defaults)
    user_text = path.read_text(encoding="utf-8")
    user = load_yaml(path)
    current = config_version(user)
    if current >= target:
        return []
    added = [p for p in missing_paths(user, defaults) if p != VERSION_KEY]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = backup_root / BACKUP_DIR
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{path.stem}-v{current}-{stamp}{path.suffix}"
    shutil.copyfile(path, backup)

    whole_sections = all("." not in p for p in added)
    blocks = [section_block(example_text, p) for p in added] if whole_sections else []
    if whole_sections and all(block is not None for block in blocks):
        text = user_text.rstrip("\n") + "\n"
        if _VERSION_LINE.search(text):
            text = _VERSION_LINE.sub(f"{VERSION_KEY}: {target}", text, count=1)
        else:
            text = f"{VERSION_KEY}: {target}\n" + text
        for block in blocks:
            text += "\n" + block + "\n"
    else:
        import yaml

        merged = fill_missing(user, defaults)
        merged[VERSION_KEY] = target
        merged = {VERSION_KEY: target, **{k: v for k, v in merged.items() if k != VERSION_KEY}}
        text = (
            f"# 由后台自动升级到 config_version {target}（{stamp}）；各项说明见模块内的 {example.name}。\n"
            f"# 升级前的文件：{BACKUP_DIR}/{backup.name}\n\n"
            + yaml.safe_dump(merged, allow_unicode=True, sort_keys=False, default_flow_style=False)
        )
    path.write_text(text, encoding="utf-8")
    LOGGER.info(
        "%s 已从 config_version %d 升级到 %d，原文件备份为 %s；新增：%s",
        path.name, current, target, backup, "、".join(added) or "（无，仅版本号）",
    )
    return added or [VERSION_KEY]
