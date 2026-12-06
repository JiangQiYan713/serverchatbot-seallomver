"""IconRenderer: flat items, isometric blocks, heads / chests / shield."""
from __future__ import annotations

import io
from typing import Any

from .elements import FOLIAGE, render_elements
from .layers import AssetLayers, _split
from .resolve import MAX_MODEL_DEPTH, pick_model, tint_color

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


class IconRenderer:
    def __init__(self, layers: AssetLayers):
        self.layers = layers

    def model_reference(self, item_id: str, cmd: float | None, item_model: str | None) -> str | None:
        found = self.model_and_tints(item_id, cmd, item_model)
        return found[0] if found else None

    def model_and_tints(self, item_id: str, cmd: float | None, item_model: str | None) -> tuple[str, list[Any] | None] | None:
        """The model an item shows and its tint sources (None = the game's
        built-in tints of pre-1.21.4 versions)."""
        ns, name = _split(item_model or item_id)
        definition = self.layers.json(ns, f"items/{name}.json")
        if isinstance(definition, dict):
            return pick_model(definition.get("model"), cmd)
        reference = f"{ns}:item/{name}"
        model = self.layers.json(ns, f"models/item/{name}.json")
        if not isinstance(model, dict):
            # Some packs only have a block model for block items.
            return (f"{ns}:block/{name}", None) if self.layers.json(ns, f"models/block/{name}.json") else None
        if cmd is not None:
            for override in model.get("overrides") or []:  # last match wins
                predicate = (override or {}).get("predicate") or {}
                value = predicate.get("custom_model_data") if isinstance(predicate, dict) else None
                if isinstance(value, (int, float)) and value <= cmd and isinstance(override.get("model"), str):
                    reference = override["model"]
        return reference, None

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
        found = self.model_and_tints(item_id, cmd, item_model)
        image = None
        ns, name = _split(item_id)
        if ns == "minecraft" and not item_model and cmd is None:
            image = self._entity_item(name)
        if image is None and found:
            image = self._render_model(found[0], item_id, color, found[1])
        if image is None:
            # Last resort: a texture named after the item.
            texture = self.layers.texture(f"minecraft:item/{name}") or self.layers.texture(f"minecraft:block/{name}")
            image = self._flat([texture]) if texture is not None else None
        if image is None:
            return None
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        return buffer.getvalue()

    def _tints(self, item_id: str, color: int | None, sources: list[Any] | None) -> dict[int, int]:
        """tintindex → RGB."""
        if sources is not None:
            result = {}
            for index, source in enumerate(sources):
                rgb = tint_color(source, color)
                if rgb is not None:
                    result[index] = rgb
            return result
        # Pre-1.21.4 the game tints these items itself.
        _, name = _split(item_id)
        if name == "firework_star":
            return {1: color if color is not None else 0x8A8A8A}
        if color is None and name.startswith("leather_"):
            color = LEATHER_DEFAULT
        return {0: color} if color is not None else {}

    def _render_model(self, reference: str, item_id: str, color: int | None,
                      tint_sources: list[Any] | None = None) -> Any:
        chain = self._chain(reference)
        if not chain:
            return None
        textures: dict[str, str] = {}
        elements = None
        generated = False
        gui = None
        for name, model in chain:
            for key, value in (model.get("textures") or {}).items():
                textures.setdefault(str(key), str(value))
            if elements is None and isinstance(model.get("elements"), list):
                elements = model["elements"]
            display = model.get("display")
            if gui is None and isinstance(display, dict) and isinstance(display.get("gui"), dict):
                gui = display["gui"]
            if name.endswith(("builtin/generated", "item/generated")):
                generated = True
                break

        def lookup(value: str | None, depth: int = 0) -> str | None:
            while value and value.startswith("#") and depth < 8:
                value = textures.get(value[1:])
                depth += 1
            return value

        tints = self._tints(item_id, color, tint_sources)
        layers = [lookup(textures.get(f"layer{i}")) for i in range(5)]
        if generated or (elements is None and layers[0]):
            images = []
            for index, ref in enumerate(layers):
                image = self.layers.texture(ref) if ref else None
                if image is None:
                    continue
                if index in tints:
                    rgb = tints[index]
                    image = _tint(image, ((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255))
                images.append(image)
            return self._flat(images) if images else None
        if elements:
            return render_elements(elements, lambda ref: self.layers.texture(lookup(ref) or ""), gui, tints,
                                   FOLIAGE if tint_sources is None else None)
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
