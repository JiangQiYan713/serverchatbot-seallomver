"""IconRenderer: flat items, isometric blocks, heads / chests / shield."""
from __future__ import annotations

import io
from typing import Any

from .layers import AssetLayers, _split
from .resolve import MAX_MODEL_DEPTH, _pick_definition

HEADS = {
    "player_head": "entity/player/wide/steve",
    "zombie_head": "entity/zombie/zombie",
    "skeleton_skull": "entity/skeleton/skeleton",
    "wither_skeleton_skull": "entity/skeleton/wither_skeleton",
    "creeper_head": "entity/creeper/creeper",
    "piglin_head": "entity/piglin/piglin",
}


CHESTS = {"chest", "trapped_chest", "ender_chest"}


ICON_SIZE = 64


LEATHER_DEFAULT = 0xA06540


FOLIAGE_TINT = (0x79, 0xC0, 0x5A)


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


def render_head(skin_png: bytes) -> bytes | None:
    """A player head icon from a skin (base layer, then the hat layer
    drawn as a slightly larger box on top)."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(skin_png)) as opened:
            skin = opened.convert("RGBA")
    except Exception:  # noqa: BLE001 - not an image
        return None
    if skin.width < 64 or skin.height < 32:
        return None
    scale = skin.width // 64

    def crop(x: int, y: int) -> Any:
        return skin.crop((x * scale, y * scale, (x + 8) * scale, (y + 8) * scale))

    icon = IconRenderer._box(crop(8, 0), crop(8, 8), crop(0, 8), 0, 8)
    hat = IconRenderer._box(crop(40, 0), crop(40, 8), crop(32, 8), -0.5, 8.5)
    icon.alpha_composite(hat)
    buffer = io.BytesIO()
    icon.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()
