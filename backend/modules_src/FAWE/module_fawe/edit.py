"""Editing schematics (module_FAWE 1.1): blocks, biomes and entities separately, written back in the file's own
format (Sponge v1 / v2 / v3), so FAWE reads the result like a file it saved itself.

The plan (sent by the website's editor, the same rules its 3D preview applies):

* ``blocks``: ``[{from, to, keepState, box}]`` in order. ``from``: a block id (every state of it), a full state
  (``minecraft:oak_stairs[facing=east,half=bottom,…]``, exactly that one) or ``*`` (every block, air included).
  ``to``: a block id or a full state; ``keepState`` carries the old state's properties over when ``to`` has none,
  only those the new block has (the server's registry says which): oak stairs → spruce stairs keep their facing,
  oak stairs → stone keep nothing. ``box``: ``[[x1, y1, z1], [x2, y2, z2]]`` in the schematic's
  own coordinates (both corners included) to change only that part, otherwise everywhere.
* ``biomes``: ``[{from, to}]``, ``from`` a biome id or ``*``.
* ``entities``: ``{remove: [index in the file's entity list], removeTypes: [entity id], removeAll}``.

Block entities (chest contents, sign text…) whose block becomes a different block are dropped, like FAWE does
when a block is replaced in game. NBT is read with its types kept (a byte stays a byte), only what the plan
touches changes.
"""
from __future__ import annotations

import gzip
import json
import re
import struct
import time
from array import array
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .schem import Limits, SchemError, click_commands, decompress

BLOCK_STATE = re.compile(r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+(?:\[[a-z0-9_]+=[a-z0-9_]+(?:,[a-z0-9_]+=[a-z0-9_]+)*\])?")
RESOURCE = re.compile(r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+")
MAX_RULES = 200
MAX_MULTIBYTE_VOLUME = 16_000_000     # palettes over 127 states: decoded one by one (slow in Python)


class EditError(ValueError):
    """The plan cannot be applied (shown to the player)."""


# ---------------------------------------------------------------- NBT with types

END, BYTE, SHORT, INT, LONG, FLOAT, DOUBLE, BYTES, STRING, LIST, COMPOUND, INTS, LONGS = range(13)
_FORMATS = {BYTE: ">b", SHORT: ">h", INT: ">i", LONG: ">q", FLOAT: ">f", DOUBLE: ">d"}


@dataclass(slots=True)
class Tag:
    """kind and value; compounds: dict name → Tag, lists: (item kind, [Tag]), arrays: raw big-endian bytes."""
    kind: int
    value: Any


class _TypedReader:
    def __init__(self, data: bytes, limits: Limits):
        self.data = memoryview(data)
        self.pos = 0
        self.limits = limits
        self.tags = 0

    def take(self, size: int) -> bytes:
        if size < 0 or self.pos + size > len(self.data):
            raise SchemError("NBT 数据不完整")
        part = bytes(self.data[self.pos:self.pos + size])
        self.pos += size
        return part

    def unpack(self, fmt: str) -> Any:
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))[0]

    def string(self) -> str:
        size = self.unpack(">H")
        if size > self.limits.max_string:
            raise SchemError("NBT 字符串太长")
        return self.take(size).decode("utf-8", errors="surrogateescape")

    def count(self, unit: int) -> int:
        n = self.unpack(">i")
        if n < 0 or n * unit > len(self.data) - self.pos:
            raise SchemError("NBT 长度无效")
        return n

    def payload(self, kind: int, depth: int) -> Tag:
        self.tags += 1
        if self.tags > self.limits.max_tags:
            raise SchemError(f"NBT 标签超过 {self.limits.max_tags} 个")
        if depth > self.limits.max_depth:
            raise SchemError(f"NBT 嵌套超过 {self.limits.max_depth} 层")
        if kind in _FORMATS:
            return Tag(kind, self.unpack(_FORMATS[kind]))
        if kind == BYTES:
            return Tag(kind, self.take(self.count(1)))
        if kind == STRING:
            return Tag(kind, self.string())
        if kind == LIST:
            inner = self.unpack(">b")
            n = self.count(1)
            if inner in _FORMATS and n > 4096:     # long number lists: kept packed
                size = struct.calcsize(_FORMATS[inner])
                self.tags += n
                return Tag(kind, (inner, self.take(n * size)))
            return Tag(kind, (inner, [self.payload(inner, depth + 1) for _ in range(n)]))
        if kind == COMPOUND:
            result: dict[str, Tag] = {}
            while True:
                inner = self.unpack(">b")
                if inner == END:
                    return Tag(kind, result)
                name = self.string()
                result[name] = self.payload(inner, depth + 1)
        if kind == INTS:
            return Tag(kind, self.take(self.count(4) * 4))
        if kind == LONGS:
            return Tag(kind, self.take(self.count(8) * 8))
        raise SchemError(f"未知的 NBT 类型 {kind}")


def read_typed(raw: bytes, limits: Limits) -> tuple[str, Tag]:
    reader = _TypedReader(raw, limits)
    if reader.unpack(">b") != COMPOUND:
        raise SchemError("不是 NBT 结构文件")
    name = reader.string()
    return name, reader.payload(COMPOUND, 0)


def _write_string(out: bytearray, text: str) -> None:
    raw = text.encode("utf-8", errors="surrogateescape")
    out += struct.pack(">H", len(raw))
    out += raw


def _write(out: bytearray, tag: Tag) -> None:
    kind, value = tag.kind, tag.value
    if kind in _FORMATS:
        out += struct.pack(_FORMATS[kind], value)
    elif kind == BYTES:
        out += struct.pack(">i", len(value))
        out += value
    elif kind == STRING:
        _write_string(out, value)
    elif kind == LIST:
        inner, items = value
        if isinstance(items, bytes):
            out += struct.pack(">bi", inner, len(items) // struct.calcsize(_FORMATS[inner]))
            out += items
        else:
            out += struct.pack(">bi", inner if items else (inner or END), len(items))
            for item in items:
                _write(out, item)
    elif kind == COMPOUND:
        for name, inner in value.items():
            out.append(inner.kind)
            _write_string(out, name)
            _write(out, inner)
        out.append(END)
    elif kind == INTS:
        out += struct.pack(">i", len(value) // 4)
        out += value
    elif kind == LONGS:
        out += struct.pack(">i", len(value) // 8)
        out += value
    else:
        raise SchemError(f"未知的 NBT 类型 {kind}")


def write_typed(name: str, root: Tag) -> bytes:
    out = bytearray([COMPOUND])
    _write_string(out, name)
    _write(out, root)
    return bytes(out)


def ints(tag: Tag | None) -> tuple[int, ...] | None:
    """An int array (or a short list of ints / doubles, floored) as numbers."""
    if tag is None:
        return None
    if tag.kind == INTS:
        return struct.unpack(f">{len(tag.value) // 4}i", tag.value)
    if tag.kind == LIST and isinstance(tag.value[1], list):
        return tuple(int(t.value // 1) for t in tag.value[1] if isinstance(t.value, (int, float)))
    return None


# ---------------------------------------------------------------- block / biome ids

def normalize_state(text: str) -> str:
    """minecraft: added, lower case, properties sorted (how the editor and the plan compare states)."""
    text = str(text).strip().lower().replace(" ", "")
    base, _, props = text.partition("[")
    base = base if ":" in base else f"minecraft:{base}"
    if not props:
        return base
    pairs = sorted(p for p in props.rstrip("]").split(",") if p)
    return f"{base}[{','.join(pairs)}]" if pairs else base


def base_id(state: str) -> str:
    return normalize_state(state).split("[", 1)[0]


def _props(state: str) -> str:
    return normalize_state(state).partition("[")[2].rstrip("]")


def _state(value: Any, what: str, wildcard: bool) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 300:
        raise EditError(f"{what}无效")
    text = value.strip().lower().replace(" ", "")
    if wildcard and text == "*":
        return "*"
    if not BLOCK_STATE.fullmatch(text):
        raise EditError(f"{what}无效：{value[:80]}")
    return normalize_state(text)


def _resource(value: Any, what: str, wildcard: bool) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise EditError(f"{what}无效")
    text = value.strip().lower()
    if wildcard and text == "*":
        return "*"
    if not RESOURCE.fullmatch(text):
        raise EditError(f"{what}无效：{value[:80]}")
    return text if ":" in text else f"minecraft:{text}"


# ---------------------------------------------------------------- the plan

@dataclass(frozen=True, slots=True)
class BlockRule:
    source: str                 # id, full state or *
    target: str
    keep_state: bool
    box: tuple[tuple[int, int, int], tuple[int, int, int]] | None

    def matches(self, state: str) -> bool:
        if self.source == "*":
            return True
        normal = normalize_state(state)
        return normal == self.source if "[" in self.source else normal.split("[", 1)[0] == self.source

    def result(self, state: str, properties: dict[str, frozenset[str]] | None = None) -> str:
        """properties: block id → its state property names (None: unknown, every property is kept)."""
        if self.keep_state and "[" not in self.target:
            pairs = [p for p in _props(state).split(",") if p]
            if properties is not None:
                allowed = properties.get(self.target, frozenset())
                pairs = [p for p in pairs if p.split("=", 1)[0] in allowed]
            return f"{self.target}[{','.join(pairs)}]" if pairs else self.target
        return self.target


@dataclass(frozen=True, slots=True)
class Plan:
    blocks: list[BlockRule] = field(default_factory=list)
    biomes: list[tuple[str, str]] = field(default_factory=list)
    remove_entities: frozenset[int] = frozenset()
    remove_types: frozenset[str] = frozenset()
    remove_all_entities: bool = False

    @property
    def empty(self) -> bool:
        return not (self.blocks or self.biomes or self.remove_entities or self.remove_types or self.remove_all_entities)

    def new_states(self) -> set[str]:
        """Block states the plan writes (``to`` values; with keepState also checked after applying)."""
        return {rule.target for rule in self.blocks}

    def new_biomes(self) -> set[str]:
        return {target for _source, target in self.biomes}


def parse_plan(raw: Any) -> Plan:
    if not isinstance(raw, dict):
        raise EditError("编辑内容无效")
    blocks_raw = raw.get("blocks") or []
    biomes_raw = raw.get("biomes") or []
    entities_raw = raw.get("entities") or {}
    if not isinstance(blocks_raw, list) or not isinstance(biomes_raw, list) or not isinstance(entities_raw, dict):
        raise EditError("编辑内容无效")
    if len(blocks_raw) > MAX_RULES or len(biomes_raw) > MAX_RULES:
        raise EditError(f"最多 {MAX_RULES} 条替换规则")
    blocks = []
    for entry in blocks_raw:
        if not isinstance(entry, dict):
            raise EditError("方块替换规则无效")
        box = entry.get("box")
        corners = None
        if box is not None:
            if (not isinstance(box, list) or len(box) != 2
                    or not all(isinstance(c, list) and len(c) == 3 for c in box)
                    or not all(isinstance(v, int) and not isinstance(v, bool) for c in box for v in c)):
                raise EditError("范围无效")
            low = tuple(min(a, b) for a, b in zip(box[0], box[1]))
            high = tuple(max(a, b) for a, b in zip(box[0], box[1]))
            corners = (low, high)
        blocks.append(BlockRule(_state(entry.get("from"), "要替换的方块", True), _state(entry.get("to"), "替换成的方块", False),
                                bool(entry.get("keepState")), corners))
    biomes = []
    for entry in biomes_raw:
        if not isinstance(entry, dict):
            raise EditError("生物群系替换规则无效")
        biomes.append((_resource(entry.get("from"), "要替换的生物群系", True),
                       _resource(entry.get("to"), "替换成的生物群系", False)))
    remove = entities_raw.get("remove") or []
    types = entities_raw.get("removeTypes") or []
    if not isinstance(remove, list) or not isinstance(types, list) or len(remove) > 100_000 or len(types) > 500:
        raise EditError("实体删除列表无效")
    if not all(isinstance(i, int) and not isinstance(i, bool) and i >= 0 for i in remove):
        raise EditError("实体编号无效")
    return Plan(blocks, biomes, frozenset(remove), frozenset(_resource(t, "实体类型", False) for t in types),
                bool(entities_raw.get("removeAll")))


# ---------------------------------------------------------------- palette data (one varint per cell)

def decode(data: bytes, count: int, limit: int = MAX_MULTIBYTE_VOLUME) -> bytearray | array:
    """bytearray when every value is one byte (palettes up to 127 entries, the usual case), else array('I')."""
    if len(data) == count:
        if max(data, default=0) >= 0x80:
            raise SchemError("方块数据无效")
        return bytearray(data)
    if count > limit:
        raise EditError(f"调色板超过 127 种、又超过 {limit:,} 格的结构不能在网页上编辑（请在游戏里用 FAWE 修改）")
    out = array("I", bytes(4 * count))
    pos = 0
    view = data
    size = len(view)
    for i in range(count):
        value = 0
        shift = 0
        while True:
            if pos >= size:
                raise SchemError("方块数据不完整")
            byte = view[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            if not byte & 0x80:
                break
            shift += 7
            if shift > 28:
                raise SchemError("方块数据无效")
        out[i] = value
    return out


def encode(values: bytearray | array, highest: int) -> bytes:
    if highest < 0x80:
        return bytes(values) if isinstance(values, bytearray) else array("B", values).tobytes()
    out = bytearray()
    for value in values:
        while value >= 0x80:
            out.append((value & 0x7F) | 0x80)
            value >>= 7
        out.append(value)
    return bytes(out)


def _remap(values: bytearray | array, mapping: list[int], rows: list[tuple[int, int]] | None = None) -> bytearray | array:
    """values[i] → mapping[values[i]], everywhere or in the given (start, end) rows."""
    if isinstance(values, bytearray) and max(mapping, default=0) < 0x80:
        table = bytes(mapping) + bytes(256 - len(mapping))
        if rows is None:
            return values.translate(table)
        for start, end in rows:
            values[start:end] = values[start:end].translate(table)
        return values
    if isinstance(values, bytearray):
        values = array("I", values)
    get = mapping.__getitem__
    if rows is None:
        return array("I", map(get, values))
    for start, end in rows:
        values[start:end] = array("I", map(get, values[start:end]))
    return values


def _counts(values: bytearray | array, size: int) -> list[int]:
    if isinstance(values, bytearray):
        return [values.count(i) for i in range(size)] if size <= 128 else _counter(values, size)
    return _counter(values, size)


def _counter(values: Any, size: int) -> list[int]:
    found = Counter(values)
    return [found.get(i, 0) for i in range(size)]


def _rows(size: tuple[int, int, int], box: tuple[tuple[int, int, int], tuple[int, int, int]]) -> list[tuple[int, int]]:
    w, h, l = size
    (x1, y1, z1), (x2, y2, z2) = box
    x1, y1, z1 = max(0, x1), max(0, y1), max(0, z1)
    x2, y2, z2 = min(w - 1, x2), min(h - 1, y2), min(l - 1, z2)
    if x1 > x2 or y1 > y2 or z1 > z2:
        return []
    return [(x1 + z * w + y * w * l, x2 + 1 + z * w + y * w * l) for y in range(y1, y2 + 1) for z in range(z1, z2 + 1)]


def _palette(tag: Tag | None, what: str) -> list[str]:
    """Palette compound (state → id) as a list by id."""
    if tag is None or tag.kind != COMPOUND:
        return []
    states: list[str | None] = [None] * len(tag.value)
    for state, index in tag.value.items():
        if index.kind != INT or not 0 <= index.value < len(states) or states[index.value] is not None:
            raise EditError(f"{what}调色板的编号不连续，网页不能编辑这个文件")
        states[index.value] = state
    return [s for s in states if s is not None]


def _compact(states: list[str], values: bytearray | array, key=normalize_state) -> tuple[list[str], bytearray | array]:
    """Drops unused palette entries and merges equal ones (the first spelling is kept)."""
    counts = _counts(values, len(states))
    order: dict[str, int] = {}
    names: list[str] = []
    mapping = [0] * len(states)
    for index, state in enumerate(states):
        if not counts[index]:
            continue
        k = key(state)
        if k not in order:
            order[k] = len(names)
            names.append(state)
        mapping[index] = order[k]
    if mapping != list(range(len(states))):
        values = _remap(values, mapping)
    return names, values


@dataclass(slots=True)
class Summary:
    blocks: int = 0             # cells changed (as matched)
    rules: list[int] = field(default_factory=list)
    biomes: int = 0
    entities: int = 0
    block_entities: int = 0
    palette: int = 0
    states: set[str] = field(default_factory=set)       # block states in the new palette
    biome_ids: set[str] = field(default_factory=set)
    old_states: set[str] = field(default_factory=set)   # … and in the file before (not checked again)
    old_biomes: set[str] = field(default_factory=set)
    commands: int = 0           # click commands / Command fields emptied (clean_commands)

    @property
    def added_states(self) -> set[str]:
        return self.states - self.old_states

    @property
    def added_biomes(self) -> set[str]:
        return self.biome_ids - self.old_biomes

    def json(self) -> dict[str, Any]:
        return {"blocks": self.blocks, "rules": self.rules, "biomes": self.biomes, "entities": self.entities,
                "blockEntities": self.block_entities, "palette": self.palette,
                **({"commands": self.commands} if self.commands else {})}


# ---------------------------------------------------------------- applying

def apply(data: bytes, plan: Plan, limits: Limits = Limits(), *, now_ms: int | None = None,
          properties: dict[str, frozenset[str]] | None = None, clean_commands: bool = False) -> tuple[bytes, Summary]:
    """The edited file (gzip, same format and version) and what changed. EditError / SchemError when it cannot.
    properties: the server's block state property names (for keepState). clean_commands: empties every click
    command (run_command in signs, books, item names…) and Command field left in block entities and entities."""
    name, root = read_typed(decompress(data, limits.max_raw), limits)
    wrapped = "Schematic" in root.value and root.value["Schematic"].kind == COMPOUND
    body: dict[str, Tag] = root.value["Schematic"].value if wrapped else root.value
    version = body.get("Version").value if body.get("Version") and body["Version"].kind == INT else 0
    if version not in (1, 2, 3):
        raise EditError("只能编辑 Sponge / WorldEdit 结构文件（.schem）；旧格式（MCEdit）请在游戏里修改")
    size = tuple((body[k].value & 0xFFFF) if k in body and isinstance(body[k].value, int) else 0
                 for k in ("Width", "Height", "Length"))
    volume = size[0] * size[1] * size[2]
    if not volume:
        raise EditError("结构的尺寸是 0")
    if volume > limits.max_volume:
        raise EditError(f"结构太大（{volume:,} 格）")
    summary = Summary()
    if version == 3:
        holder = body.get("Blocks")
        if holder is None or holder.kind != COMPOUND:
            raise EditError("结构文件没有方块数据")
        block_tags = holder.value
        palette_key, data_key, entities_key = "Palette", "Data", "BlockEntities"
    else:
        block_tags = body
        palette_key, data_key = "Palette", "BlockData"
        entities_key = "BlockEntities" if version == 2 else "TileEntities"
    states = _palette(block_tags.get(palette_key), "方块")
    raw_blocks = block_tags.get(data_key)
    if not states or raw_blocks is None or raw_blocks.kind != BYTES:
        raise EditError("结构文件没有方块数据")
    summary.old_states = {normalize_state(s) for s in states}
    if plan.blocks:
        values = decode(raw_blocks.value, volume)
        if (max(values) if len(values) else 0) >= len(states):
            raise SchemError("方块数据超出调色板")
        block_entities = block_tags.get(entities_key)
        tracked = []        # (block entity, index, old base id)
        if block_entities is not None and block_entities.kind == LIST and isinstance(block_entities.value[1], list):
            w, _h, l = size
            for entry in block_entities.value[1]:
                pos = ints(entry.value.get("Pos")) if entry.kind == COMPOUND else None
                if pos and len(pos) == 3 and all(0 <= p < s for p, s in zip(pos, size)):
                    index = pos[0] + pos[2] * w + pos[1] * w * l
                    tracked.append((entry, index, base_id(states[values[index]])))
                else:
                    tracked.append((entry, -1, ""))
        states = list(states)
        lookup = {normalize_state(s): i for i, s in enumerate(states)}
        counts: list[int] | None = None
        for rule in plan.blocks:
            matching = [i for i, s in enumerate(states) if rule.matches(s)]
            if not matching:
                summary.rules.append(0)
                continue
            if rule.box is None:
                counts = counts if counts is not None and len(counts) == len(states) else _counts(values, len(states))
                changed = sum(counts[i] for i in matching)
                for i in matching:
                    states[i] = rule.result(states[i], properties)
                lookup = {}
                for i, s in enumerate(states):
                    lookup.setdefault(normalize_state(s), i)
                summary.rules.append(changed)
                summary.blocks += changed
                continue
            rows = _rows(size, rule.box)
            mapping = list(range(len(states)))
            for i in matching:
                target = normalize_state(rule.result(states[i], properties))
                if target not in lookup:
                    lookup[target] = len(states)
                    states.append(target)
                    mapping.append(len(mapping))
                mapping[i] = lookup[target]
            hits = set(matching)
            if isinstance(values, bytearray):
                flags = bytes(1 if i in hits else 0 for i in range(256))
                changed = sum(values[a:b].translate(flags).count(1) for a, b in rows)
            else:
                changed = sum(1 for a, b in rows for v in values[a:b] if v in hits)
            values = _remap(values, mapping, rows)
            counts = None
            summary.rules.append(changed)
            summary.blocks += changed
        names, values = _compact(states, values)
        block_tags[palette_key] = Tag(COMPOUND, {s: Tag(INT, i) for i, s in enumerate(names)})
        block_tags[data_key] = Tag(BYTES, encode(values, len(names) - 1))
        if version != 3 and "PaletteMax" in body:
            body["PaletteMax"] = Tag(INT, len(names))
        if tracked:
            kept = []
            for entry, index, old in tracked:
                if index < 0 or base_id(names[values[index]]) == old:
                    kept.append(entry)
                else:
                    summary.block_entities += 1
            block_entities.value = (block_entities.value[0], kept)
        states = names
    summary.palette = len(states)
    summary.states = {normalize_state(s) for s in states}
    _biomes(body, version, size, plan, summary)
    _entities(body, plan, summary)
    if clean_commands:
        for key in ("BlockEntities", "TileEntities", "Entities", "Blocks"):
            if key in body:
                summary.commands += _clean(body[key], 0)
    _touch(body, now_ms)
    return gzip.compress(write_typed(name, root), compresslevel=6, mtime=0), summary


def _biomes(body: dict[str, Tag], version: int, size: tuple[int, int, int], plan: Plan, summary: Summary) -> None:
    if version == 3:
        holder = body.get("Biomes")
        tags = holder.value if holder is not None and holder.kind == COMPOUND else None
        palette_key, data_key, count = "Palette", "Data", size[0] * size[1] * size[2]
    else:
        tags = body
        palette_key, data_key, count = "BiomePalette", "BiomeData", size[0] * size[2]
    if tags is None or palette_key not in tags:
        if plan.biomes:
            raise EditError("这个结构文件没有保存生物群系（复制时没有用 //copy -b），不能编辑生物群系")
        return
    names = _palette(tags.get(palette_key), "生物群系")
    summary.biome_ids = summary.old_biomes = {n.lower() for n in names}
    if not plan.biomes:
        return
    raw = tags.get(data_key)
    if raw is None or raw.kind != BYTES:
        raise EditError("结构文件的生物群系数据无效")
    values = decode(raw.value, count)
    counts = _counts(values, len(names))
    names = list(names)
    for source, target in plan.biomes:
        for i, name in enumerate(names):
            current = name.lower() if ":" in name else f"minecraft:{name.lower()}"
            if source == "*" or current == source:
                if current != target:
                    summary.biomes += counts[i]
                names[i] = target
    names, values = _compact(names, values, key=str.lower)
    tags[palette_key] = Tag(COMPOUND, {n: Tag(INT, i) for i, n in enumerate(names)})
    tags[data_key] = Tag(BYTES, encode(values, len(names) - 1))
    if version != 3 and "BiomePaletteMax" in tags:
        tags["BiomePaletteMax"] = Tag(INT, len(names))
    summary.biome_ids = {n.lower() for n in names}


def _entities(body: dict[str, Tag], plan: Plan, summary: Summary) -> None:
    if not (plan.remove_entities or plan.remove_types or plan.remove_all_entities):
        return
    holder = body.get("Entities")
    if holder is None or holder.kind != LIST or not isinstance(holder.value[1], list):
        return
    kept = []
    for index, entry in enumerate(holder.value[1]):
        raw_id = (entry.value.get("Id") or entry.value.get("id")) if entry.kind == COMPOUND else None
        entity = str(raw_id.value).lower() if raw_id is not None and raw_id.kind == STRING else ""
        entity = entity if ":" in entity or not entity else f"minecraft:{entity}"
        if plan.remove_all_entities or index in plan.remove_entities or entity in plan.remove_types:
            summary.entities += 1
        else:
            kept.append(entry)
    holder.value = (holder.value[0], kept)


def _touch(body: dict[str, Tag], now_ms: int | None) -> None:
    """Metadata.Date: when it was edited (what FAWE shows as the save time)."""
    meta = body.get("Metadata")
    if meta is not None and meta.kind == COMPOUND:
        meta.value["Date"] = Tag(LONG, int(time.time() * 1000) if now_ms is None else now_ms)


# ---------------------------------------------------------------- what players without OP may not upload

def strip_plan(ids: set[str] | frozenset[str], strip: frozenset[str], entities: frozenset[str]) -> Plan:
    """Blocks in ``strip`` become air (their block entities go with them), ``entities`` are removed."""
    return Plan(blocks=[BlockRule(block, "minecraft:air", False, None) for block in sorted(set(ids) & strip)],
                remove_types=entities)


_RUN = re.compile(r"run_command", re.IGNORECASE)


def _clean_json(value: Any) -> int:
    """Text components (JSON): click events that run commands get an empty command."""
    count = 0
    if isinstance(value, list):
        return sum(_clean_json(v) for v in value)
    if isinstance(value, dict):
        for key in ("clickEvent", "click_event"):
            event = value.get(key)
            if isinstance(event, dict) and str(event.get("action", "")).lower() == "run_command":
                for field_name in ("value", "command"):
                    if field_name in event and event[field_name] != "":
                        event[field_name] = ""
                        count += 1
                if "value" not in event and "command" not in event:
                    event["value"] = ""
                    count += 1
        for inner in value.values():
            count += _clean_json(inner)
    return count


def _clean(tag: Tag, depth: int) -> int:
    """Empties commands in an NBT value (in place); how many."""
    if depth > 64:
        return 0
    count = 0
    if tag.kind == COMPOUND:
        action = tag.value.get("action")
        if action is not None and action.kind == STRING and action.value.lower() == "run_command":
            for field_name in ("value", "command"):     # 1.21.5+ text components as NBT: click_event.command
                inner = tag.value.get(field_name)
                if inner is not None and inner.kind == STRING and inner.value:
                    inner.value = ""
                    count += 1
        for name, inner in tag.value.items():
            if name == "action" and inner.kind == STRING:     # the event stays, its command is emptied above
                continue
            if name == "Command" and inner.kind == STRING:
                if inner.value:
                    inner.value = ""
                    count += 1
                continue
            count += _clean(inner, depth + 1)
    elif tag.kind == LIST and isinstance(tag.value[1], list):
        for inner in tag.value[1]:
            count += _clean(inner, depth + 1)
    elif tag.kind == STRING and _RUN.search(tag.value):
        try:
            parsed = json.loads(tag.value)
        except ValueError:
            parsed = None
        found = _clean_json(parsed) if isinstance(parsed, (dict, list)) else 0
        if found:
            tag.value = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
            count += found
        if click_commands(tag.value):     # not JSON (SNBT text and the like), or still there: written empty
            tag.value = ""
            count += 1
    return count
