"""Reading uploaded schematics safely: gzip and NBT with hard limits (sizes, depth, tag counts), the Sponge
formats v1 / v2 / v3 (what FAWE and WorldEdit write; FAWE 2.16's ``//schem save`` writes v3) and old MCEdit
``.schematic`` files, and what may be dangerous in them.

FAWE / WorldEdit themselves do not limit how much a schematic may decompress to or how deeply its NBT nests
(their readers allocate what the file declares), so a file put into a schematics folder is checked here first.

Layouts (from the Sponge specification and FAWE 2.16.3's readers / writers):

* v3: root ``{Schematic: {Version 3, DataVersion, Width, Height, Length, Offset, Metadata {Name, Author, Date,
  WorldEdit {Origin [x, y, z], Version, EditingPlatform, Platforms}}, Blocks {Palette, Data, BlockEntities},
  Biomes {Palette, Data}, Entities}}``; ``Offset`` is the minimum corner relative to the origin (the player's
  position when copying, where ``//paste`` puts it back).
* v2: root ``Schematic {Version 2, DataVersion, Width, Height, Length, Offset, Metadata {WEOffsetX/Y/Z,
  FAWEVersion…}, PaletteMax, Palette, BlockData, BlockEntities, Entities, BiomePalette, BiomeData}``;
  ``WEOffsetX/Y/Z`` is the minimum corner relative to the origin, ``Offset`` the minimum corner in the world.
* v1: like v2 with ``TileEntities``; MCEdit: ``Blocks`` / ``Data`` byte arrays (numeric ids, 1.12 and older).

Block data is a varint per block, ordered ``x + z * Width + y * Width * Length``.
"""
from __future__ import annotations

import json
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable

GZIP_MAGIC = b"\x1f\x8b"


class SchemError(ValueError):
    """Not a schematic we accept (broken, too big, not gzip / NBT)."""


class BombError(SchemError):
    """Inflates past the limit (a decompression bomb)."""


class Cancelled(Exception):
    """The progress callback asked to stop."""


@dataclass(frozen=True, slots=True)
class Limits:
    max_file: int = 20 * 1024 * 1024          # compressed bytes
    max_raw: int = 256 * 1024 * 1024          # decompressed bytes
    max_volume: int = 64_000_000              # Width × Height × Length
    max_depth: int = 32                       # NBT nesting
    max_tags: int = 2_000_000                 # NBT tags in all
    max_string: int = 65_535


# ---------------------------------------------------------------- gzip / NBT

def decompress(data: bytes, limit: int, progress: Callable[[int, int], bool | None] | None = None) -> bytes:
    """gzip, at most ``limit`` bytes out (a small file may expand enormously: checked while inflating).
    ``progress(read, inflated)`` after each step (compressed bytes read, bytes out); returning False stops
    (Cancelled)."""
    if not data.startswith(GZIP_MAGIC):
        raise SchemError("不是 gzip 压缩的结构文件")
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = bytearray()
    view = memoryview(data)
    step = 1 << 18
    out_step = 8 << 20
    try:
        for start in range(0, len(view), step):
            chunk = view[start:start + step]
            end = start + len(chunk)
            while chunk:
                out += inflater.decompress(chunk, min(out_step, limit + 1 - len(out)))
                chunk = inflater.unconsumed_tail
                if progress is not None and progress(end - len(chunk), len(out)) is False:
                    raise Cancelled()
                if len(out) > limit:
                    raise BombError(f"解压后超过 {limit // 1024 // 1024} MB（可能是压缩炸弹）")
        out += inflater.flush()
    except zlib.error as error:
        raise SchemError("gzip 数据损坏") from error
    if len(out) > limit:
        raise BombError(f"解压后超过 {limit // 1024 // 1024} MB（可能是压缩炸弹）")
    if not inflater.eof:
        raise SchemError("gzip 数据不完整")
    return bytes(out)


class _Reader:
    """Big-endian NBT. Arrays are kept as bytes (int arrays as tuples), compounds as dicts."""

    def __init__(self, data: bytes, limits: Limits):
        self.data = data
        self.pos = 0
        self.limits = limits
        self.tags = 0

    def take(self, size: int) -> bytes:
        if size < 0 or self.pos + size > len(self.data):
            raise SchemError("NBT 数据不完整")
        part = self.data[self.pos:self.pos + size]
        self.pos += size
        return part

    def unpack(self, fmt: str) -> Any:
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.take(size))[0]

    def string(self) -> str:
        size = self.unpack(">H")
        if size > self.limits.max_string:
            raise SchemError("NBT 字符串太长")
        return self.take(size).decode("utf-8", errors="replace")

    def payload(self, kind: int, depth: int) -> Any:
        self.tags += 1
        if self.tags > self.limits.max_tags:
            raise SchemError(f"NBT 标签超过 {self.limits.max_tags} 个")
        if depth > self.limits.max_depth:
            raise SchemError(f"NBT 嵌套超过 {self.limits.max_depth} 层")
        if kind == 1:
            return self.unpack(">b")
        if kind == 2:
            return self.unpack(">h")
        if kind == 3:
            return self.unpack(">i")
        if kind == 4:
            return self.unpack(">q")
        if kind == 5:
            return self.unpack(">f")
        if kind == 6:
            return self.unpack(">d")
        if kind == 7:
            return self.take(self._length(1))
        if kind == 8:
            return self.string()
        if kind == 9:
            inner = self.unpack(">b")
            count = self._length(1)
            if inner == 0 and count:
                raise SchemError("NBT 列表类型无效")
            if inner in (1, 2, 3, 4, 5, 6) and count > 4096:
                size = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}[inner]
                self.tags += count
                return _Numbers(self.take(count * size), inner)
            return [self.payload(inner, depth + 1) for _ in range(count)]
        if kind == 10:
            result: dict[str, Any] = {}
            while True:
                inner = self.unpack(">b")
                if inner == 0:
                    return result
                name = self.string()
                result[name] = self.payload(inner, depth + 1)
        if kind == 11:
            count = self._length(4)
            return struct.unpack(f">{count}i", self.take(count * 4)) if count <= 64 else _Numbers(self.take(count * 4), 3)
        if kind == 12:
            return _Numbers(self.take(self._length(8) * 8), 4)
        raise SchemError(f"未知的 NBT 类型 {kind}")

    def _length(self, unit: int) -> int:
        count = self.unpack(">i")
        if count < 0 or count * unit > len(self.data) - self.pos:
            raise SchemError("NBT 长度无效")
        return count


@dataclass(frozen=True, slots=True)
class _Numbers:
    """A long numeric list / array, kept packed (only its length matters here)."""
    raw: bytes
    kind: int

    def __len__(self) -> int:
        return len(self.raw) // {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}[self.kind]


def read_nbt(raw: bytes, limits: Limits) -> tuple[str, dict[str, Any]]:
    reader = _Reader(raw, limits)
    if reader.unpack(">b") != 10:
        raise SchemError("不是 NBT 结构文件")
    name = reader.string()
    root = reader.payload(10, 0)
    return name, root


# ---------------------------------------------------------------- what is in it

COMMAND_BLOCKS = {"minecraft:command_block", "minecraft:chain_command_block", "minecraft:repeating_command_block"}
COMMAND_ENTITIES = {"minecraft:command_block_minecart"}
CAREFUL_BLOCKS = {"minecraft:structure_block": "结构方块", "minecraft:jigsaw": "拼图方块",
                  "minecraft:spawner": "刷怪笼", "minecraft:trial_spawner": "试炼刷怪笼"}
UNOBTAINABLE = {"minecraft:bedrock", "minecraft:barrier", "minecraft:end_portal_frame", "minecraft:end_portal",
                "minecraft:end_gateway", "minecraft:nether_portal", "minecraft:light", "minecraft:structure_void",
                "minecraft:reinforced_deepslate", "minecraft:budding_amethyst", "minecraft:spawner",
                "minecraft:trial_spawner", "minecraft:vault"}
_CLICK = re.compile(r"run_command", re.IGNORECASE)

# DataVersion → game version (the first data version of each; newer files show "1.21.4 之后")
DATA_VERSIONS = [(1519, "1.13"), (1631, "1.13.2"), (1952, "1.14"), (1976, "1.14.4"), (2225, "1.15"), (2230, "1.15.2"),
                 (2566, "1.16"), (2586, "1.16.5"), (2724, "1.17"), (2730, "1.17.1"), (2860, "1.18"), (2975, "1.18.2"),
                 (3105, "1.19"), (3120, "1.19.2"), (3218, "1.19.3"), (3337, "1.19.4"), (3463, "1.20"),
                 (3465, "1.20.1"), (3578, "1.20.2"), (3698, "1.20.3"), (3700, "1.20.4"), (3837, "1.20.5"),
                 (3839, "1.20.6"), (3953, "1.21"), (3955, "1.21.1"), (4080, "1.21.2"), (4082, "1.21.3"),
                 (4189, "1.21.4")]


def game_version(data_version: int | None) -> str:
    if not data_version:
        return ""
    if data_version < DATA_VERSIONS[0][0]:
        return "1.13 之前"
    if data_version > DATA_VERSIONS[-1][0]:
        return f"{DATA_VERSIONS[-1][1]} 之后"
    found = ""
    for number, name in DATA_VERSIONS:
        if number <= data_version:
            found = name
    exact = any(number == data_version for number, _ in DATA_VERSIONS)
    return found if exact else f"约 {found}"


@dataclass(slots=True)
class Report:
    format: str                       # sponge-1 / sponge-2 / sponge-3 / mcedit
    version: int
    data_version: int | None
    game: str
    size: tuple[int, int, int]
    volume: int
    origin: tuple[int, int, int]      # the paste point in the schematic's own coordinates (0..size-1 mostly)
    copied_at: tuple[int, int, int] | None
    palette: int
    block_entities: int
    entities: int
    biomes: int
    meta: dict[str, Any]
    preview: bool
    danger: list[str] = field(default_factory=list)     # refused for players without OP
    notes: list[str] = field(default_factory=list)      # shown, not refused
    ids: frozenset[str] = frozenset()                   # block ids in the palette (not sent)

    def json(self) -> dict[str, Any]:
        return {"format": self.format, "version": self.version, "dataVersion": self.data_version, "game": self.game,
                "size": list(self.size), "volume": self.volume, "origin": list(self.origin),
                "copiedAt": list(self.copied_at) if self.copied_at else None, "palette": self.palette,
                "blockEntities": self.block_entities, "entities": self.entities, "biomes": self.biomes,
                "meta": self.meta, "preview": self.preview, "danger": self.danger, "notes": self.notes}


def _int(value: Any, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _triple(value: Any) -> tuple[int, int, int] | None:
    if isinstance(value, tuple) and len(value) == 3 and all(isinstance(v, int) for v in value):
        return value
    return None


def _id(entry: dict[str, Any]) -> str:
    raw = entry.get("Id", entry.get("id", ""))
    return raw if isinstance(raw, str) else ""


def _block_id(state: str) -> str:
    base = state.split("[", 1)[0].strip().lower()
    return base if ":" in base else f"minecraft:{base}"


def inspect(data: bytes, limits: Limits = Limits(), progress: Callable[[int, int], bool | None] | None = None) -> Report:
    """Checks a whole file (gzip, NBT, layout, limits) and reports what is in it. SchemError when refused
    (BombError: inflates past the limit). progress: see decompress."""
    if len(data) > limits.max_file:
        raise SchemError(f"文件超过 {limits.max_file // 1024 // 1024} MB")
    _name, root = read_nbt(decompress(data, limits.max_raw, progress), limits)
    body = root.get("Schematic") if isinstance(root.get("Schematic"), dict) else root
    version = _int(body.get("Version"), 0)
    if "Blocks" in body and isinstance(body.get("Blocks"), bytes):
        return _mcedit(body, limits)
    if version not in (1, 2, 3):
        raise SchemError("不是 Sponge / WorldEdit 结构文件（没有 Version 1–3）")
    width, height, length = (_int(body.get(k)) & 0xFFFF for k in ("Width", "Height", "Length"))
    volume = width * height * length
    if not volume:
        raise SchemError("结构的尺寸是 0")
    if volume > limits.max_volume:
        raise SchemError(f"结构太大：{width}×{height}×{length} = {volume:,} 格（上限 {limits.max_volume:,}）")
    meta_raw = body.get("Metadata") if isinstance(body.get("Metadata"), dict) else {}
    if version == 3:
        blocks = body.get("Blocks") if isinstance(body.get("Blocks"), dict) else {}
        palette = blocks.get("Palette") if isinstance(blocks.get("Palette"), dict) else {}
        block_data = blocks.get("Data")
        block_entities = blocks.get("BlockEntities") if isinstance(blocks.get("BlockEntities"), list) else []
        biomes = body.get("Biomes") if isinstance(body.get("Biomes"), dict) else {}
        biome_palette = biomes.get("Palette") if isinstance(biomes.get("Palette"), dict) else {}
        offset = _triple(body.get("Offset")) or (0, 0, 0)
        worldedit = meta_raw.get("WorldEdit") if isinstance(meta_raw.get("WorldEdit"), dict) else {}
        origin_world = _triple(worldedit.get("Origin"))
        relative = offset
    else:
        palette = body.get("Palette") if isinstance(body.get("Palette"), dict) else {}
        block_data = body.get("BlockData")
        block_entities = body.get("BlockEntities" if version == 2 else "TileEntities")
        block_entities = block_entities if isinstance(block_entities, list) else []
        biome_palette = body.get("BiomePalette") if isinstance(body.get("BiomePalette"), dict) else {}
        worldedit = {}
        we = tuple(_int(meta_raw.get(k), 0) for k in ("WEOffsetX", "WEOffsetY", "WEOffsetZ"))
        has_we = any(k in meta_raw for k in ("WEOffsetX", "WEOffsetY", "WEOffsetZ"))
        relative = we if has_we else (0, 0, 0)
        minimum = _triple(body.get("Offset"))
        origin_world = (tuple(m - r for m, r in zip(minimum, relative)) if minimum and has_we else None)
    if not isinstance(block_data, bytes):
        raise SchemError("结构文件没有方块数据")
    if not palette:
        raise SchemError("结构文件没有方块调色板")
    if len(palette) > 1_000_000 or not all(isinstance(v, int) and 0 <= v < 1 << 21 for v in palette.values()):
        raise SchemError("方块调色板无效")
    # one varint per block: at least 1 byte, at most 3 (palette ids < 2^21)
    if not volume <= len(block_data) <= volume * 3:
        raise SchemError("方块数据的长度和尺寸不符")
    entities = body.get("Entities") if isinstance(body.get("Entities"), list) else []
    report = Report(format=f"sponge-{version}", version=version, data_version=_int(body.get("DataVersion"), 0) or None,
                    game=game_version(_int(body.get("DataVersion"), 0) or None), size=(width, height, length),
                    volume=volume, origin=tuple(-v for v in relative), copied_at=origin_world, palette=len(palette),
                    block_entities=len(block_entities), entities=len(entities), biomes=len(biome_palette),
                    meta=_meta(meta_raw, worldedit), preview=True)
    _scan(report, palette, block_entities, entities)
    return report


def _meta(meta: dict[str, Any], worldedit: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, out in (("Name", "name"), ("Author", "author"), ("FAWEVersion", "fawe")):
        if isinstance(meta.get(key), (str, int)):
            result[out] = str(meta[key])[:200]
    if isinstance(meta.get("Date"), int):
        result["date"] = meta["Date"]
    mods = meta.get("RequiredMods")
    if isinstance(mods, list):
        result["requiredMods"] = [str(m)[:100] for m in mods[:50] if isinstance(m, str)]
    for key, out in (("Version", "worldedit"), ("EditingPlatform", "platform")):
        if isinstance(worldedit.get(key), (str, int)):
            result[out] = str(worldedit[key])[:200]
    return result


def _scan(report: Report, palette: dict[str, int], block_entities: list[Any], entities: list[Any]) -> None:
    ids = {_block_id(state) for state in palette}
    report.ids = frozenset(ids)
    commands = sorted(ids & COMMAND_BLOCKS)
    if commands:
        report.danger.append("含有命令方块：" + "、".join(commands))
    careful = [label for block, label in CAREFUL_BLOCKS.items() if block in ids]
    if careful:
        report.notes.append("含有" + "、".join(careful))
    unobtainable = sorted(ids & UNOBTAINABLE - set(CAREFUL_BLOCKS))
    if unobtainable:
        report.notes.append("含有生存模式拿不到的方块：" + "、".join(unobtainable))
    command_entities = sorted({_id(e) for e in entities if isinstance(e, dict)} & COMMAND_ENTITIES)
    if command_entities:
        report.danger.append("含有命令方块矿车")
    clicks = 0
    commands_in_data = 0
    for entry in [*block_entities, *entities]:
        if not isinstance(entry, dict):
            continue
        commands_in_data += _commands(entry)
        if click_commands(entry):
            clicks += 1
    if clicks:
        report.danger.append(f"有 {clicks} 处点击后执行命令的文字（告示牌、书、物品名等）")
    if commands_in_data and not commands:
        report.danger.append("方块或实体数据里写有命令")


def _live_click(event: Any) -> bool:
    return (isinstance(event, dict) and str(event.get("action", "")).lower() == "run_command"
            and any(isinstance(event.get(k), str) and event.get(k) for k in ("value", "command")))


def _json_clicks(value: Any, depth: int = 0) -> bool:
    if depth > 40:
        return False
    if isinstance(value, list):
        return any(_json_clicks(v, depth + 1) for v in value)
    if isinstance(value, dict):
        if _live_click(value.get("clickEvent")) or _live_click(value.get("click_event")):
            return True
        return any(_json_clicks(v, depth + 1) for v in value.values())
    return False


def click_commands(value: Any, depth: int = 0) -> bool:
    """Whether a click event that runs a (non-empty) command is in an NBT value: text components as JSON
    strings, as NBT (1.21.5+), or anything else mentioning run_command that is not JSON."""
    if depth > 40:
        return False
    if isinstance(value, str):
        if not _CLICK.search(value):
            return False
        try:
            parsed = json.loads(value)
        except ValueError:
            return True
        return _json_clicks(parsed) if isinstance(parsed, (dict, list)) else True
    if isinstance(value, dict):
        if _live_click(value):
            return True
        return any(click_commands(inner, depth + 1) for key, inner in value.items() if key != "action")
    if isinstance(value, list):
        return any(click_commands(inner, depth + 1) for inner in value)
    return False


def _commands(value: Any, depth: int = 0) -> int:
    """Non-empty Command fields (command blocks and their minecarts)."""
    if depth > 40:
        return 0
    if isinstance(value, dict):
        return sum(1 if key == "Command" and isinstance(inner, str) and inner else _commands(inner, depth + 1)
                   for key, inner in value.items())
    if isinstance(value, list):
        return sum(_commands(inner, depth + 1) for inner in value)
    return 0


def _mcedit(body: dict[str, Any], limits: Limits) -> Report:
    width, height, length = (_int(body.get(k)) & 0xFFFF for k in ("Width", "Height", "Length"))
    volume = width * height * length
    if not volume:
        raise SchemError("结构的尺寸是 0")
    if volume > limits.max_volume:
        raise SchemError(f"结构太大：{width}×{height}×{length} = {volume:,} 格（上限 {limits.max_volume:,}）")
    if len(body["Blocks"]) != volume:
        raise SchemError("方块数据的长度和尺寸不符")
    entities = body.get("Entities") if isinstance(body.get("Entities"), list) else []
    tiles = body.get("TileEntities") if isinstance(body.get("TileEntities"), list) else []
    relative = tuple(_int(body.get(k), 0) for k in ("WEOffsetX", "WEOffsetY", "WEOffsetZ"))
    report = Report(format="mcedit", version=0, data_version=None, game="1.12 及以前", size=(width, height, length),
                    volume=volume, origin=tuple(-v for v in relative), copied_at=None, palette=0,
                    block_entities=len(tiles), entities=len(entities), biomes=0, meta={}, preview=False)
    # numeric ids: 137 command block, 210 repeating, 211 chain
    if any(b in body["Blocks"] for b in (bytes([137]), bytes([210]), bytes([211]))):
        report.danger.append("含有命令方块")
    report.notes.append("旧格式（MCEdit，1.12 及以前的数字方块 ID）：可以上传和下载，网页不能预览")
    _scan(report, {}, tiles, entities)
    return report
