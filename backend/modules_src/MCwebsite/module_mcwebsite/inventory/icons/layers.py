"""Texture layers (server resource pack over vanilla) and what is kept from a client jar / pack."""
from __future__ import annotations

import io
import json
import re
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


# Banner cloth and pattern masks (textures/entity/banner/<pattern>.png).
KEPT_ENTITY_PREFIXES = ("textures/entity/banner/", "textures/entity/banner_base.png")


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


PACK_KINDS = ("textures/", "models/", "items/")


def _kept(ns: str, rest: str, *, only_minecraft: bool) -> bool:
    if rest in KEPT_LANGS:
        return True
    if only_minecraft:  # the client jar: only item / block assets and a few entity textures
        return ns == "minecraft" and (rest.startswith(KEPT_KINDS) or rest in KEPT_ENTITY
                                      or rest.startswith(KEPT_ENTITY_PREFIXES))
    # A resource pack: every model, item definition and texture, wherever the
    # pack keeps them (furniture packs use folders such as textures/nw/ or
    # models/custom/, referenced as "minecraft:nw/…").
    return rest.startswith(PACK_KINDS)  # includes textures/entity/banner/ of packs that restyle banners


def overlay_entries(mcmeta: Any) -> list[dict[str, Any]]:
    """pack.mcmeta "overlays.entries", each {"directory", "low", "high"}
    (pack format range, inclusive), in the order listed (later wins)."""
    entries: list[dict[str, Any]] = []
    overlays = mcmeta.get("overlays") if isinstance(mcmeta, dict) else None
    listed = overlays.get("entries") if isinstance(overlays, dict) else None
    for entry in listed if isinstance(listed, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("directory"), str):
            continue
        directory = entry["directory"]
        if not OVERLAY_DIRECTORY.fullmatch(directory):
            continue
        low, high = _format_range(entry)
        if low is None:
            continue
        entries.append({"directory": directory, "low": low, "high": high})
    return entries


OVERLAY_DIRECTORY = re.compile(r"[a-z0-9_.-]{1,64}")


def _format_number(value: Any) -> float | None:
    """A pack format: 46, or [69, 0] / 69.0 (major.minor, 1.21.9+)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list) and value and all(isinstance(v, int) and not isinstance(v, bool) for v in value):
        return float(value[0]) + (float(value[1]) / 1000 if len(value) > 1 else 0.0)
    return None


def _format_range(entry: dict[str, Any]) -> tuple[float | None, float | None]:
    low = _format_number(entry.get("min_format"))
    high = _format_number(entry.get("max_format"))
    formats = entry.get("formats")
    if isinstance(formats, dict):
        low = low if low is not None else _format_number(formats.get("min_inclusive"))
        high = high if high is not None else _format_number(formats.get("max_inclusive"))
    elif isinstance(formats, list) and len(formats) == 2:
        low = low if low is not None else _format_number(formats[0])
        high = high if high is not None else _format_number(formats[1])
    elif formats is not None:
        single = _format_number(formats)
        low = low if low is not None else single
        high = high if high is not None else single
    if low is None and high is not None:
        low = 0.0
    if low is not None and high is None:
        high = low
    return low, high


def overlays_for(entries: list[dict[str, Any]], pack_format: float | None) -> list[str]:
    """The overlay directories that apply to a game of ``pack_format``,
    highest priority first."""
    if pack_format is None:
        return []
    major = float(int(pack_format))
    chosen = [e["directory"] for e in entries
              if e["low"] is not None and int(e["low"]) <= major <= int(e["high"])]
    return list(reversed(chosen))


def extract_assets(archive: zipfile.ZipFile, target: Path, *, only_minecraft: bool) -> int:
    """Copies the assets a renderer needs out of a client jar or resource
    pack zip into the segment archives in ``target``. A pack's overlay
    folders (pack.mcmeta "overlays") go into ``target/overlays/<dir>/`` and
    their format ranges into ``target/overlays.json``.
    Returns the number of files kept."""
    target.mkdir(parents=True, exist_ok=True)
    overlays: list[dict[str, Any]] = []
    if not only_minecraft:
        try:
            overlays = overlay_entries(json.loads(archive.read("pack.mcmeta").decode("utf-8-sig")))
        except (KeyError, UnicodeDecodeError, ValueError, zipfile.BadZipFile):
            overlays = []
    directories = {e["directory"] for e in overlays}
    writers: dict[tuple[str, str], zipfile.ZipFile] = {}
    count = 0
    try:
        for info in archive.infolist():
            name = info.filename
            if info.is_dir() or "\\" in name:
                continue
            layer = ""
            if not name.startswith("assets/"):
                head, _, tail = name.partition("/")
                if head not in directories or not tail.startswith("assets/"):
                    continue
                layer, name = head, tail
            parts = name.split("/", 2)
            if len(parts) < 3:
                continue
            _, ns, rest = parts
            if not _kept(ns, rest, only_minecraft=only_minecraft):
                continue
            if not _safe_relative(name) or not rest.endswith((".png", ".json", ".mcmeta")):
                continue
            if info.file_size > 4 * 1024 * 1024:
                continue
            folder = target / "overlays" / layer if layer else target
            write_member(writers, folder, name, archive.read(info), key=layer)
            count += 1
    finally:
        for writer in writers.values():
            writer.close()
    if overlays:
        (target / "overlays.json").write_text(json.dumps(overlays), encoding="utf-8")
    return count


def pack_roots(root: Path, pack_format: float | None) -> list[Path]:
    """A pack's layer folders for a game of ``pack_format``: the overlays
    that apply (highest priority first), then the pack itself."""
    try:
        entries = json.loads((root / "overlays.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        entries = []
    roots = [root / "overlays" / d for d in overlays_for(entries if isinstance(entries, list) else [], pack_format)]
    return [r for r in roots if r.is_dir()] + [root]


def write_member(writers: dict[Any, zipfile.ZipFile], target: Path, name: str, data: bytes, key: str = "") -> None:
    segment = segment_of(name.split("/", 2)[2])
    writer = writers.get((key, segment))
    if writer is None:
        target.mkdir(parents=True, exist_ok=True)
        writer = writers[(key, segment)] = zipfile.ZipFile(target / f"{segment}.zip", "a")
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
        self.tick = 0                                   # game tick animated textures are drawn at
        self.animated: dict[str, list[tuple[int, int]]] = {}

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
        """The texture as RGBA. Animated textures (a .png.mcmeta with
        "animation") give the frame shown at ``self.tick`` and are noted in
        ``self.animated`` (reference → timeline)."""
        from PIL import Image

        ns, path = _split(reference)
        data = self.read(ns, f"textures/{path}.png")
        if data is None:
            return None
        try:
            with Image.open(io.BytesIO(data)) as image:
                image = image.convert("RGBA")
        except Exception:  # noqa: BLE001 - not an image
            return None
        width, height = image.size
        if height > width and width > 0:  # a strip of frames
            count = height // width
            timeline = self.animation(ns, path, count)
            index = 0
            if timeline:
                self.animated[f"{ns}:{path}"] = timeline
                index = frame_at(timeline, self.tick)
            image = image.crop((0, index * width, width, (index + 1) * width))
        return image

    def animation(self, ns: str, path: str, count: int) -> list[tuple[int, int]] | None:
        """[(frame index, ticks)…] from textures/<path>.png.mcmeta."""
        meta = self.json(ns, f"textures/{path}.png.mcmeta")
        animation = meta.get("animation") if isinstance(meta, dict) else None
        if not isinstance(animation, dict) or count < 2:
            return None
        default = animation.get("frametime", 1)
        default = default if isinstance(default, int) and not isinstance(default, bool) and default > 0 else 1
        frames = animation.get("frames")
        timeline = []
        for frame in frames if isinstance(frames, list) else range(count):
            index, ticks = frame, default
            if isinstance(frame, dict):
                index, ticks = frame.get("index"), frame.get("time", default)
            if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count:
                continue
            if not isinstance(ticks, int) or isinstance(ticks, bool) or ticks <= 0:
                ticks = default
            timeline.append((index, min(ticks, 20 * 60)))
            if len(timeline) >= 512:
                break
        return timeline if len(timeline) > 1 else None


def frame_at(timeline: list[tuple[int, int]], tick: int) -> int:
    period = sum(ticks for _, ticks in timeline)
    tick %= period
    for index, ticks in timeline:
        if tick < ticks:
            return index
        tick -= ticks
    return timeline[-1][0]
