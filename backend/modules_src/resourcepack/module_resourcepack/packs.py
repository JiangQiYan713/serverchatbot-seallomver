"""Checking an uploaded resource pack (without unpacking it) and writing it for server.properties."""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MCMETA_MAX = 256 * 1024


class PackError(ValueError):
    pass


@dataclass(slots=True)
class PackInfo:
    sha1: str
    size: int
    files: int
    pack_format: int | None = None
    description: str = ""
    warnings: list[str] = field(default_factory=list)


def sha1_of(path: Path) -> str:
    digest = hashlib.sha1()  # noqa: S324 - Minecraft's resource-pack-sha1 is SHA-1
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _text(value: Any, depth: int = 0) -> str:
    """A text component (string, list or {text, extra, translate}) as plain text."""
    if depth > 8:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(_text(v, depth + 1) for v in value[:50])
    if isinstance(value, dict):
        return str(value.get("text") or value.get("translate") or "") + _text(value.get("extra") or [], depth + 1)
    return ""


def inspect(path: Path) -> PackInfo:
    """sha1, size and what pack.mcmeta says; PackError when it is no zip at all."""
    size = path.stat().st_size
    try:
        with zipfile.ZipFile(path) as archive:
            names = [info for info in archive.infolist() if not info.is_dir()]
            info = PackInfo(sha1="", size=size, files=len(names))
            root = next((i for i in names if i.filename == "pack.mcmeta"), None)
            if root is None:
                nested = sorted((i for i in names if i.filename.endswith("/pack.mcmeta")), key=lambda i: i.filename.count("/"))
                if nested:
                    info.warnings.append(f"pack.mcmeta 不在压缩包最外层（在 {nested[0].filename.rsplit('/', 1)[0]}/ 里）："
                                         "客户端认不出这个资源包，请进入那个文件夹全选后再压缩")
                else:
                    info.warnings.append("压缩包里没有 pack.mcmeta：这不是一个资源包")
            elif root.file_size > MCMETA_MAX:
                info.warnings.append("pack.mcmeta 太大，没有读取")
            else:
                try:
                    meta = json.loads(archive.read(root).decode("utf-8-sig"))
                    pack = meta.get("pack") if isinstance(meta, dict) else None
                    if not isinstance(pack, dict):
                        raise ValueError
                    form = pack.get("pack_format")
                    info.pack_format = form if isinstance(form, int) and not isinstance(form, bool) else None
                    info.description = re.sub(r"§.", "", _text(pack.get("description")))[:300]
                    if info.pack_format is None:
                        info.warnings.append("pack.mcmeta 里没有 pack_format")
                except (ValueError, UnicodeDecodeError, RuntimeError):
                    info.warnings.append("pack.mcmeta 不是有效的 JSON")
            if any(i.flag_bits & 0x1 for i in names):
                info.warnings.append("压缩包里有加密的文件：客户端读不了")
            if not any(i.filename.startswith("assets/") for i in names) and root is not None:
                info.warnings.append("压缩包最外层没有 assets/ 文件夹：这个资源包可能什么都不改")
    except zipfile.BadZipFile as error:
        raise PackError("不是有效的 zip 文件") from error
    info.sha1 = sha1_of(path)
    return info


# Java Properties: a backslash before ":" "=" "#" "!" (and the backslash itself) keeps them literal; before "/"
# it is simply dropped when read, so escaping it as well is harmless (as asked, and as some panels write it)
_ESCAPE = {"\\": "\\\\", ":": "\\:", "=": "\\=", "#": "\\#", "!": "\\!", "/": "\\/", " ": "\\ "}


def properties_value(url: str) -> str:
    return "".join(_ESCAPE.get(c, c) for c in url)


def properties_lines(url: str, sha1: str) -> str:
    return f"resource-pack={properties_value(url)}\nresource-pack-sha1={sha1}"
