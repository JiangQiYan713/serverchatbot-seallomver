"""Where shared files live on disk.

Files are stored under DataAndConfig/data_MCwebsite/web/share/ in the folder
of their tag path, e.g. a file tagged PCL (客户端 → 电脑 → java → PCL) is
web/share/客户端/电脑/java/PCL/<file name>. The website never serves this
folder directly; downloads go through /api/share with a login check.
"""
from __future__ import annotations

import re
from pathlib import Path

# Characters Windows forbids in names, path separators and control characters.
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
UPLOADS = ".uploads"


def clean_name(text: str, limit: int = 120) -> str:
    """A safe file or folder name ('' when nothing usable is left)."""
    name = _BAD.sub("_", text).strip().strip(".")
    if name.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)),
                                       *(f"LPT{i}" for i in range(10))}:
        name = "_" + name
    return name[:limit]


def parse_tag_path(text: str) -> list[str]:
    """"客户端/电脑/java/PCL" → ["客户端", "电脑", "java", "PCL"]; raises ValueError."""
    parts = [part.strip() for part in str(text).replace("\\", "/").split("/") if part.strip()]
    if not parts:
        raise ValueError("请选择或填写标签")
    if len(parts) > 8:
        raise ValueError("标签最多 8 级")
    names = []
    for part in parts:
        name = clean_name(part, 32)
        if not name or name != part:
            raise ValueError(f"标签“{part}”含有不能用于文件夹名的字符（\\ / : * ? \" < > |）")
        names.append(name)
    return names


def unique_path(folder: Path, filename: str) -> Path:
    """folder/filename, or folder/"name (2).ext" … when taken."""
    candidate = folder / filename
    stem, suffix = Path(filename).stem, Path(filename).suffix
    number = 2
    while candidate.exists():
        candidate = folder / f"{stem} ({number}){suffix}"
        number += 1
    return candidate


def extension(filename: str) -> str:
    suffix = Path(filename).suffix.lower().lstrip(".")
    return suffix[:16] if suffix.isalnum() else ""


def inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
