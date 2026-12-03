"""Item icons for the inventory widgets.

Textures come from two layers, the first one that has a file wins:

1. the server's resource pack (server.properties ``resource-pack`` as the
   plugin reports it, or ``inventory.resource_pack_url``);
2. the vanilla client of the server's Minecraft version, downloaded from
   Mojang on first use (only item / block textures, models, item
   definitions and the zh_cn / en_us names are kept). Mojang's files are
   not shipped with this module.

Icons are rendered with Pillow: flat items from their ``layer0..n``
textures, blocks as a small isometric box from their model's faces. Item
models are followed through 1.21.4+ item definitions (``items/*.json``:
model / range_dispatch on custom_model_data / select / condition /
composite / special) and through pre-1.21.4 ``overrides`` with a
``custom_model_data`` predicate, so custom items from the server pack show
their own textures.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import shutil
import time
import zipfile
from collections import OrderedDict
from pathlib import Path, PurePosixPath
from typing import Any

import aiohttp

from app.network import RouteSessions, read_limited

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite")
VERSION_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
RESOURCES = "https://resources.download.minecraft.net"
KEPT_KINDS = ("textures/item/", "textures/block/", "models/item/", "models/block/", "items/")
# Entity textures used for items the game draws as entities (heads, shield).
KEPT_ENTITY = (
    "textures/entity/player/wide/steve.png", "textures/entity/zombie/zombie.png",
    "textures/entity/skeleton/skeleton.png", "textures/entity/skeleton/wither_skeleton.png",
    "textures/entity/creeper/creeper.png", "textures/entity/piglin/piglin.png",
    "textures/entity/shield_base_nopattern.png",
)
HEADS = {
    "player_head": "entity/player/wide/steve",
    "zombie_head": "entity/zombie/zombie",
    "skeleton_skull": "entity/skeleton/skeleton",
    "wither_skeleton_skull": "entity/skeleton/wither_skeleton",
    "creeper_head": "entity/creeper/creeper",
    "piglin_head": "entity/piglin/piglin",
}
CHESTS = {"chest", "trapped_chest", "ender_chest"}
KEPT_LANGS = ("lang/en_us.json", "lang/zh_cn.json")
MAX_CLIENT_BYTES = 120 * 1024 * 1024
MAX_JSON_BYTES = 32 * 1024 * 1024
ICON_SIZE = 64
MAX_MODEL_DEPTH = 16
LEATHER_DEFAULT = 0xA06540
FOLIAGE_TINT = (0x79, 0xC0, 0x5A)
COMPLETE = ".complete"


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


# ---------------------------------------------------------------- resolving


def _pick_definition(node: Any, cmd: float | None, depth: int = 0) -> str | None:
    """The model reference an items/*.json "model" node shows by default."""
    if not isinstance(node, dict) or depth > MAX_MODEL_DEPTH:
        return None
    kind = str(node.get("type", "")).removeprefix("minecraft:")
    if kind == "model":
        model = node.get("model")
        return str(model) if isinstance(model, str) else None
    if kind == "range_dispatch":
        entries = [e for e in node.get("entries") or [] if isinstance(e, dict)]
        if node.get("property", "").removeprefix("minecraft:") == "custom_model_data":
            value = cmd if cmd is not None else 0.0
            chosen = None
            for entry in sorted(entries, key=lambda e: float(e.get("threshold", 0))):
                if float(entry.get("threshold", 0)) <= value:
                    chosen = entry
            if chosen is not None:
                return _pick_definition(chosen.get("model"), cmd, depth + 1)
        if "fallback" in node:
            return _pick_definition(node.get("fallback"), cmd, depth + 1)
        return _pick_definition(entries[0].get("model"), cmd, depth + 1) if entries else None
    if kind == "select":
        if "fallback" in node:
            return _pick_definition(node.get("fallback"), cmd, depth + 1)
        cases = [c for c in node.get("cases") or [] if isinstance(c, dict)]
        return _pick_definition(cases[0].get("model"), cmd, depth + 1) if cases else None
    if kind == "condition":
        return _pick_definition(node.get("on_false"), cmd, depth + 1)
    if kind == "composite":
        for child in node.get("models") or []:
            found = _pick_definition(child, cmd, depth + 1)
            if found:
                return found
        return None
    if kind == "special":
        base = node.get("base")
        return str(base) if isinstance(base, str) else None
    return None


class IconRenderer:
    def __init__(self, layers: AssetLayers):
        self.layers = layers

    def model_reference(self, item_id: str, cmd: float | None, item_model: str | None) -> str | None:
        ns, name = _split(item_model or item_id)
        definition = self.layers.json(ns, f"items/{name}.json")
        if isinstance(definition, dict):
            return _pick_definition(definition.get("model"), cmd)
        reference = f"{ns}:item/{name}"
        model = self.layers.json(ns, f"models/item/{name}.json")
        if not isinstance(model, dict):
            # Some packs only have a block model for block items.
            return f"{ns}:block/{name}" if self.layers.json(ns, f"models/block/{name}.json") else None
        if cmd is not None:
            for override in model.get("overrides") or []:  # last match wins
                predicate = (override or {}).get("predicate") or {}
                value = predicate.get("custom_model_data")
                if isinstance(value, (int, float)) and value <= cmd and isinstance(override.get("model"), str):
                    reference = override["model"]
        return reference

    def _chain(self, reference: str) -> list[tuple[str, dict[str, Any]]]:
        chain = []
        current: str | None = reference
        for _ in range(MAX_MODEL_DEPTH):
            if not current:
                break
            ns, path = _split(current)
            if path.startswith("builtin/"):
                chain.append((path, {}))
                break
            model = self.layers.json(ns, f"models/{path}.json")
            if not isinstance(model, dict):
                break
            chain.append((f"{ns}:{path}", model))
            parent = model.get("parent")
            current = str(parent) if isinstance(parent, str) else None
        return chain

    def render(self, item_id: str, cmd: float | None = None, item_model: str | None = None,
               color: int | None = None) -> bytes | None:
        reference = self.model_reference(item_id, cmd, item_model)
        image = None
        ns, name = _split(item_id)
        if ns == "minecraft" and not item_model and cmd is None:
            image = self._entity_item(name)
        if image is None and reference:
            image = self._render_model(reference, item_id, color)
        if image is None:
            # Last resort: a texture named after the item.
            _, name = _split(item_id)
            texture = self.layers.texture(f"minecraft:item/{name}") or self.layers.texture(f"minecraft:block/{name}")
            image = self._flat([texture]) if texture is not None else None
        if image is None:
            return None
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()

    def _render_model(self, reference: str, item_id: str, color: int | None) -> Any:
        chain = self._chain(reference)
        if not chain:
            return None
        textures: dict[str, str] = {}
        elements = None
        generated = False
        for name, model in chain:
            for key, value in (model.get("textures") or {}).items():
                textures.setdefault(str(key), str(value))
            if elements is None and isinstance(model.get("elements"), list):
                elements = model["elements"]
            if name.endswith(("builtin/generated", "item/generated")):
                generated = True

        def lookup(value: str | None, depth: int = 0) -> str | None:
            while value and value.startswith("#") and depth < 8:
                value = textures.get(value[1:])
                depth += 1
            return value

        layers = [lookup(textures.get(f"layer{i}")) for i in range(5)]
        if generated or (elements is None and layers[0]):
            images = [self.layers.texture(ref) for ref in layers if ref]
            images = [image for image in images if image is not None]
            if not images:
                return None
            if color is None and "leather_" in item_id:
                color = LEATHER_DEFAULT
            if color is not None and images:
                images[0] = _tint(images[0], ((color >> 16) & 255, (color >> 8) & 255, color & 255))
            return self._flat(images)
        if elements:
            return self._block(elements, lookup)
        particle = lookup(textures.get("particle"))
        texture = self.layers.texture(particle) if particle else None
        return self._flat([texture]) if texture is not None else None

    def _entity_item(self, name: str) -> Any:
        """Items the game draws from entity models: heads, chests, shield."""
        if name in HEADS:
            skin = self.layers.texture(f"minecraft:{HEADS[name]}")
            if skin is None:
                return None
            scale = skin.width // 64 or 1
            crop = lambda x, y: skin.crop((x * scale, y * scale, (x + 8) * scale, (y + 8) * scale))  # noqa: E731
            return self._box(crop(8, 0), crop(8, 8), crop(0, 8), 0, 8)
        if name in CHESTS:
            particle = "minecraft:block/obsidian" if name == "ender_chest" else "minecraft:block/oak_planks"
            texture = self.layers.texture(particle)
            return self._box(texture, texture, texture, 0, 14) if texture is not None else None
        if name == "shield":
            texture = self.layers.texture("minecraft:entity/shield_base_nopattern")
            if texture is None:
                return None
            scale = texture.width // 64 or 1
            front = texture.crop((1 * scale, 1 * scale, 13 * scale, 23 * scale))
            from PIL import Image

            canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
            height = ICON_SIZE - 4
            width = height * 12 // 22
            canvas.alpha_composite(front.resize((width, height), Image.NEAREST), ((ICON_SIZE - width) // 2, 2))
            return canvas
        return None

    @staticmethod
    def _flat(images: list[Any]) -> Any:
        from PIL import Image

        canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
        for image in images:
            canvas.alpha_composite(image.resize((ICON_SIZE, ICON_SIZE), Image.NEAREST))
        return canvas

    def _block(self, elements: list[Any], lookup: Any) -> Any:
        from PIL import Image

        boxes = [e for e in elements if isinstance(e, dict) and isinstance(e.get("from"), list)]
        if not boxes:
            return None
        low = min(float(e["from"][1]) for e in boxes)
        high = max(float(e["to"][1]) for e in boxes)
        main = max(boxes, key=lambda e: _volume(e))
        faces = main.get("faces") or {}

        def face(*names: str) -> Any:
            for name in names:
                info = faces.get(name)
                if isinstance(info, dict):
                    texture = self.layers.texture(lookup(info.get("texture")) or "")
                    if texture is not None:
                        if "tintindex" in info:
                            texture = _tint(texture, FOLIAGE_TINT)
                        return texture
            return None

        top = face("up", "north", "south")
        left = face("south", "north", "west", "east")
        right = face("east", "west", "south", "north")
        if top is None and left is None:
            return None
        return self._box(top, left, right, low, high)

    @staticmethod
    def _box(top: Any, left: Any, right: Any, low: float, high: float) -> Any:
        """An isometric box: ``low``/``high`` are the model's y range (0–16)."""
        from PIL import Image

        canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
        s = ICON_SIZE / 64
        height = max(2.0, (high - low)) / 16 * 32 * s
        drop = (16 - high) / 16 * 32 * s
        t = (32 * s, 2 * s + drop)
        r = (60 * s, 16 * s + drop)
        b = (32 * s, 30 * s + drop)
        l_ = (4 * s, 16 * s + drop)
        down = lambda p: (p[0], p[1] + height)  # noqa: E731
        if left is not None:
            _paste_face(canvas, _shade(left, 0.8), l_, b, down(l_))
        if right is not None:
            _paste_face(canvas, _shade(right, 0.62), b, r, down(b))
        if top is not None:
            _paste_face(canvas, top, l_, t, b)
        return canvas


def _volume(element: dict[str, Any]) -> float:
    try:
        a, b = element["from"], element["to"]
        return abs((b[0] - a[0]) * (b[1] - a[1]) * (b[2] - a[2]))
    except (KeyError, TypeError, IndexError):
        return 0.0


def _tint(image: Any, rgb: tuple[int, int, int]) -> Any:
    from PIL import Image

    r, g, b, a = image.split()
    tinted = Image.merge("RGBA", (
        r.point(lambda v: v * rgb[0] // 255),
        g.point(lambda v: v * rgb[1] // 255),
        b.point(lambda v: v * rgb[2] // 255),
        a,
    ))
    return tinted


def _shade(image: Any, factor: float) -> Any:
    from PIL import Image

    r, g, b, a = image.split()
    return Image.merge("RGBA", tuple(c.point(lambda v: int(v * factor)) for c in (r, g, b)) + (a,))


def _paste_face(canvas: Any, texture: Any, origin: tuple[float, float],
                u_end: tuple[float, float], v_end: tuple[float, float]) -> None:
    """Draws ``texture`` onto the parallelogram origin → u_end (texture x)
    and origin → v_end (texture y)."""
    from PIL import Image, ImageDraw

    width, height = texture.size
    ax, ay = (u_end[0] - origin[0]) / width, (u_end[1] - origin[1]) / width
    bx, by = (v_end[0] - origin[0]) / height, (v_end[1] - origin[1]) / height
    determinant = ax * by - ay * bx
    if abs(determinant) < 1e-9:
        return
    # Inverse map: output (x, y) → texture (u, v)
    ia, ib = by / determinant, -bx / determinant
    id_, ie = -ay / determinant, ax / determinant
    ox, oy = origin
    coefficients = (ia, ib, -(ia * ox + ib * oy), id_, ie, -(id_ * ox + ie * oy))
    layer = texture.transform(canvas.size, Image.AFFINE, coefficients, resample=Image.NEAREST)
    mask = Image.new("L", canvas.size, 0)
    corner = (u_end[0] + v_end[0] - origin[0], u_end[1] + v_end[1] - origin[1])
    ImageDraw.Draw(mask).polygon([origin, u_end, corner, v_end], fill=255)
    alpha = Image.composite(layer.getchannel("A"), Image.new("L", canvas.size, 0), mask)
    layer.putalpha(alpha)
    canvas.alpha_composite(layer)


# ------------------------------------------------------------------ manager


class ItemAssets:
    """Downloads and caches the texture layers; renders icons on demand."""

    def __init__(self, root: Path, http: RouteSessions, *, vanilla: bool, pack_max_bytes: int):
        self.root = root
        self.http = http
        self.vanilla_enabled = vanilla
        self.pack_max_bytes = pack_max_bytes
        self.version = ""
        self.pack_key = ""
        self.status = "未开始"
        self.error = ""
        self._lock = asyncio.Lock()
        self._renderer: IconRenderer | None = None
        self._icons: OrderedDict[str, bytes | None] = OrderedDict()
        self._names: dict[str, str] = {}

    # The download runs in the background; requests never wait for it.
    async def prepare(self, version: str, pack_url: str, pack_sha1: str) -> None:
        if self._lock.locked():
            return
        async with self._lock:
            try:
                changed = False
                if self.vanilla_enabled and version and version != self.version:
                    await self._ensure_vanilla(version)
                    self.version = version
                    changed = True
                key = hashlib.sha1((pack_url + "|" + pack_sha1).encode()).hexdigest()[:16] if pack_url else ""
                if key != self.pack_key:
                    if pack_url:
                        await self._ensure_pack(pack_url, pack_sha1, key)
                    self.pack_key = key
                    changed = True
                if changed or self._renderer is None:
                    self._reset()
                self.status = "就绪"
                self.error = ""
            except Exception as error:
                self.status = "失败"
                self.error = str(error) or type(error).__name__
                LOGGER.warning("物品材质准备失败：%s", self.error)

    def _reset(self) -> None:
        roots = []
        if self.pack_key:
            roots.append(self.root / f"pack-{self.pack_key}")
        if self.version:
            roots.append(self.root / f"vanilla-{self.version}")
        self._renderer = IconRenderer(AssetLayers(roots))
        self._icons.clear()
        self._names = {}
        if self.version:
            for lang in ("en_us", "zh_cn"):
                path = self.root / f"vanilla-{self.version}" / "assets" / "minecraft" / "lang" / f"{lang}.json"
                try:
                    self._names.update(json.loads(path.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    pass

    def ready(self) -> bool:
        return self._renderer is not None

    def info(self) -> dict[str, Any]:
        return {"status": self.status, "error": self.error, "version": self.version,
                "resourcePack": bool(self.pack_key)}

    def name(self, key: str) -> str | None:
        return self._names.get(key)

    def item_name(self, item_id: str) -> str:
        ns, path = _split(item_id)
        return self._names.get(f"item.{ns}.{path}") or self._names.get(f"block.{ns}.{path}") or path

    def icon(self, item_id: str, cmd: float | None, item_model: str | None, color: int | None) -> bytes | None:
        if self._renderer is None:
            return None
        key = f"{item_id}|{cmd}|{item_model}|{color}"
        if key in self._icons:
            self._icons.move_to_end(key)
            return self._icons[key]
        try:
            data = self._renderer.render(item_id, cmd, item_model, color)
        except Exception:
            LOGGER.exception("渲染物品图标 %s 失败", item_id)
            data = None
        self._icons[key] = data
        while len(self._icons) > 2048:
            self._icons.popitem(last=False)
        return data

    async def _get_json(self, url: str) -> Any:
        async def fetch(session: Any) -> Any:
            async with session.get(url) as response:
                if response.status != 200:
                    raise AssetError(f"{url} 返回 HTTP {response.status}")
                data = await read_limited(response, MAX_JSON_BYTES)
                if data is None:
                    raise AssetError(f"{url} 过大")
                return json.loads(data)

        return await self.http.request(fetch)

    async def _get_bytes(self, url: str, limit: int) -> bytes:
        async def fetch(session: Any) -> bytes:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=900, sock_read=120)) as response:
                if response.status != 200:
                    raise AssetError(f"下载失败：HTTP {response.status}")
                if response.content_length and response.content_length > limit:
                    raise AssetError("文件过大")
                data = await read_limited(response, limit)
                if data is None:
                    raise AssetError("文件过大")
                return data

        return await self.http.request(fetch)

    async def _ensure_vanilla(self, version: str) -> None:
        target = self.root / f"vanilla-{version}"
        if (target / COMPLETE).is_file():
            return
        self.status = f"正在下载 Minecraft {version} 原版材质"
        LOGGER.info("%s（只提取物品和方块的材质与模型）……", self.status)
        manifest = await self._get_json(VERSION_MANIFEST)
        entry = next((v for v in manifest.get("versions", []) if v.get("id") == version), None)
        if entry is None:
            raise AssetError(f"Mojang 版本列表里没有 {version}")
        details = await self._get_json(entry["url"])
        client = (details.get("downloads") or {}).get("client") or {}
        data = await self._get_bytes(client["url"], MAX_CLIENT_BYTES)
        if client.get("sha1") and hashlib.sha1(data).hexdigest() != client["sha1"]:
            raise AssetError("客户端 jar 的 SHA-1 校验失败")
        temporary = self.root / f".tmp-vanilla-{version}"
        shutil.rmtree(temporary, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            count = await asyncio.to_thread(extract_assets, archive, temporary, only_minecraft=True)
        index_url = (details.get("assetIndex") or {}).get("url")
        if index_url:
            index = await self._get_json(index_url)
            item = (index.get("objects") or {}).get("minecraft/lang/zh_cn.json")
            if item and isinstance(item.get("hash"), str):
                digest = item["hash"]
                lang = await self._get_bytes(f"{RESOURCES}/{digest[:2]}/{digest}", 8 * 1024 * 1024)
                if hashlib.sha1(lang).hexdigest() == digest:
                    path = temporary / "assets" / "minecraft" / "lang" / "zh_cn.json"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(lang)
        (temporary / COMPLETE).write_text(str(time.time()), encoding="utf-8")
        shutil.rmtree(target, ignore_errors=True)
        temporary.rename(target)
        LOGGER.info("Minecraft %s 原版材质已就绪（%d 个文件）", version, count)

    async def _ensure_pack(self, url: str, sha1: str, key: str) -> None:
        target = self.root / f"pack-{key}"
        if (target / COMPLETE).is_file():
            return
        self.status = "正在下载服务器资源包"
        LOGGER.info("正在下载服务器资源包 %s ……", url)
        data = await self._get_bytes(url, self.pack_max_bytes)
        if sha1 and len(sha1) == 40 and hashlib.sha1(data).hexdigest() != sha1.lower():
            raise AssetError("服务器资源包的 SHA-1 与 server.properties 中的 resource-pack-sha1 不一致")
        temporary = self.root / f".tmp-pack-{key}"
        shutil.rmtree(temporary, ignore_errors=True)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                count = await asyncio.to_thread(extract_assets, archive, temporary, only_minecraft=False)
        except zipfile.BadZipFile as error:
            raise AssetError("服务器资源包不是有效的 zip") from error
        (temporary / COMPLETE).write_text(url, encoding="utf-8")
        shutil.rmtree(target, ignore_errors=True)
        temporary.rename(target)
        LOGGER.info("服务器资源包已就绪（%d 个文件）", count)
        for old in self.root.glob("pack-*"):
            if old != target:
                shutil.rmtree(old, ignore_errors=True)
