"""Texture layers (server resource pack over vanilla) and what is kept from a client jar / pack."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

KEPT_KINDS = ("textures/item/", "textures/block/", "models/item/", "models/block/", "items/")


KEPT_ENTITY = (
    "textures/entity/player/wide/steve.png", "textures/entity/zombie/zombie.png",
    "textures/entity/skeleton/skeleton.png", "textures/entity/skeleton/wither_skeleton.png",
    "textures/entity/creeper/creeper.png", "textures/entity/piglin/piglin.png",
    "textures/entity/shield_base_nopattern.png",
)


KEPT_LANGS = ("lang/en_us.json", "lang/zh_cn.json")


class AssetError(Exception):
    pass


def _split(reference: str, default_ns: str = "minecraft") -> tuple[str, str]:
    reference = reference.strip()
    if ":" in reference:
        ns, path = reference.split(":", 1)
        return ns or default_ns, path
    return default_ns, reference


def _safe_relative(path: str) -> bool:
    pure = PurePosixPath(path)
    return bool(pure.parts) and not pure.is_absolute() and all(p not in {"", ".", ".."} for p in pure.parts)


def extract_assets(archive: zipfile.ZipFile, target: Path, *, only_minecraft: bool) -> int:
    """Copies assets/<ns>/{textures,models,items,lang} files out of a client
    jar or resource pack zip. Returns the number of files written."""
    count = 0
    for info in archive.infolist():
        name = info.filename
        if info.is_dir() or "\\" in name or not name.startswith("assets/"):
            continue
        parts = name.split("/", 2)
        if len(parts) < 3:
            continue
        _, ns, rest = parts
        if only_minecraft and ns != "minecraft":
            continue
        if not (rest.startswith(KEPT_KINDS) or rest in KEPT_LANGS or (ns == "minecraft" and rest in KEPT_ENTITY)):
            continue
        if not _safe_relative(name) or not rest.endswith((".png", ".json", ".mcmeta")):
            continue
        if info.file_size > 4 * 1024 * 1024:
            continue
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(archive.read(info))
        count += 1
    return count


class AssetLayers:
    """Looks files up in the layer roots (each holding ``assets/<ns>/…``)."""

    def __init__(self, roots: list[Path]):
        self.roots = [r for r in roots if r.is_dir()]
        self._json: dict[str, Any] = {}

    def file(self, ns: str, relative: str) -> Path | None:
        for root in self.roots:
            path = root / "assets" / ns / relative
            if path.is_file():
                return path
        return None

    def json(self, ns: str, relative: str) -> Any:
        key = f"{ns}/{relative}"
        if key not in self._json:
            path = self.file(ns, relative)
            try:
                self._json[key] = json.loads(path.read_text(encoding="utf-8-sig")) if path else None
            except (OSError, ValueError):
                self._json[key] = None
        return self._json[key]

    def texture(self, reference: str) -> Any:
        from PIL import Image

        ns, path = _split(reference)
        found = self.file(ns, f"textures/{path}.png")
        if found is None:
            return None
        try:
            with Image.open(found) as image:
                image = image.convert("RGBA")
        except Exception:
            return None
        width, height = image.size
        if height > width and width > 0:  # animated: first frame
            image = image.crop((0, 0, width, width))
        return image
