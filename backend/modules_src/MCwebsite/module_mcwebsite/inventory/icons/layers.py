"""Texture layers (server resource pack over vanilla) and what is kept from a client jar / pack."""
from __future__ import annotations

import io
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


# A cache is a few compressed segments instead of thousands of loose files:
# <cache>/textures.zip, models.zip, items.zip, lang.zip, each holding
# assets/<ns>/<kind>/… . PNGs are stored as they are (already compressed),
# JSON is deflated.
SEGMENTS = ("textures", "models", "items", "lang")


def segment_of(rest: str) -> str:
    return rest.split("/", 1)[0]


def extract_assets(archive: zipfile.ZipFile, target: Path, *, only_minecraft: bool) -> int:
    """Copies assets/<ns>/{textures,models,items,lang} files out of a client
    jar or resource pack zip into the segment archives in ``target``.
    Returns the number of files kept."""
    target.mkdir(parents=True, exist_ok=True)
    writers: dict[str, zipfile.ZipFile] = {}
    count = 0
    try:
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
            write_member(writers, target, name, archive.read(info))
            count += 1
    finally:
        for writer in writers.values():
            writer.close()
    return count


def write_member(writers: dict[str, zipfile.ZipFile], target: Path, name: str, data: bytes) -> None:
    segment = segment_of(name.split("/", 2)[2])
    writer = writers.get(segment)
    if writer is None:
        writer = writers[segment] = zipfile.ZipFile(target / f"{segment}.zip", "a")
    method = zipfile.ZIP_STORED if name.endswith(".png") else zipfile.ZIP_DEFLATED
    writer.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, compress_type=method, compresslevel=9)


class AssetLayers:
    """Looks files up in the layer caches (each a folder of segment zips);
    the first layer that has a file wins."""

    def __init__(self, roots: list[Path]):
        self._archives: list[tuple[zipfile.ZipFile, set[str]]] = []
        for root in roots:
            for segment in SEGMENTS:
                path = root / f"{segment}.zip"
                if path.is_file():
                    archive = zipfile.ZipFile(path)
                    self._archives.append((archive, set(archive.namelist())))
        self._json: dict[str, Any] = {}

    def close(self) -> None:
        for archive, _ in self._archives:
            archive.close()
        self._archives.clear()

    def read(self, ns: str, relative: str) -> bytes | None:
        name = f"assets/{ns}/{relative}"
        for archive, names in self._archives:
            if name in names:
                try:
                    return archive.read(name)
                except (OSError, zipfile.BadZipFile, KeyError):
                    return None
        return None

    def json(self, ns: str, relative: str) -> Any:
        key = f"{ns}/{relative}"
        if key not in self._json:
            data = self.read(ns, relative)
            try:
                self._json[key] = json.loads(data.decode("utf-8-sig")) if data else None
            except (UnicodeDecodeError, ValueError):
                self._json[key] = None
        return self._json[key]

    def texture(self, reference: str) -> Any:
        from PIL import Image

        ns, path = _split(reference)
        data = self.read(ns, f"textures/{path}.png")
        if data is None:
            return None
        try:
            with Image.open(io.BytesIO(data)) as image:
                image = image.convert("RGBA")
        except Exception:
            return None
        width, height = image.size
        if height > width and width > 0:  # animated: first frame
            image = image.crop((0, 0, width, width))
        return image
