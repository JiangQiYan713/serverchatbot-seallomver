"""Block faces for 3D previews (module_FAWE's schematic viewer, 2.11.0-beta.10): which texture each side of a
block shows, from the same layers as the item icons (the server's resource packs over vanilla), packed into
one atlas.

The cache keeps ``models/block`` and ``textures/block`` (not ``blockstates``), so a block's model is found by
name (``block/<id>``, then the usual variants such as ``_bottom`` / ``_off`` / ``_stage0``) and drawn as a
cube: each side gets the texture of the model's largest element face pointing that way. Faces the game tints
(``tintindex``) get the plains colours (grass, foliage, water).
"""
from __future__ import annotations

import io
from typing import Any, Callable

from .layers import AssetLayers, _split

# the order module_FAWE's mesher uses: +X, -X, +Y, -Y, +Z, -Z
SIDES = ("east", "west", "up", "down", "south", "north")
GRASS, FOLIAGE, WATER = 0x91BD59, 0x77AB2F, 0x3F76E4
SPECIAL_FOLIAGE = {"birch_leaves": 0x80A755, "spruce_leaves": 0x619961, "mangrove_leaves": 0x92C648}
VARIANTS = ("", "_bottom", "_bottom_left", "_floor", "_off", "_inactive", "_stage0", "_age0", "_0", "_side",
            "_inventory", "_post", "_single", "_noside", "_lower", "_down", "_top")
MAX_TILES = 4096
MAX_TILE = 64
MAX_DEPTH = 16


def _tint(name: str) -> int:
    if name in ("water", "bubble_column") or name.endswith("cauldron"):
        return WATER
    if name in SPECIAL_FOLIAGE:
        return SPECIAL_FOLIAGE[name]
    if "leaves" in name or name in ("vine", "melon_stem", "pumpkin_stem", "attached_melon_stem",
                                    "attached_pumpkin_stem"):
        return FOLIAGE
    return GRASS


class BlockFaces:
    def __init__(self, layers: AssetLayers):
        self.layers = layers

    def _chain(self, reference: str) -> list[dict[str, Any]]:
        chain = []
        current: str | None = reference
        for _ in range(MAX_DEPTH):
            if not current:
                break
            ns, path = _split(current)
            if path.startswith("builtin/"):
                break
            model = self.layers.json(ns, f"models/{path}.json")
            if not isinstance(model, dict):
                break
            chain.append(model)
            parent = model.get("parent")
            current = str(parent) if isinstance(parent, str) else None
        return chain

    def faces(self, block_id: str) -> tuple[list[str | None], list[int]]:
        """Texture references of the six sides (None: unknown) and their tints (-1: none)."""
        ns, name = _split(block_id)
        chain: list[dict[str, Any]] = []
        for suffix in VARIANTS:
            chain = self._chain(f"{ns}:block/{name}{suffix}")
            if chain:
                break
        textures: dict[str, str] = {}
        elements = None
        for model in chain:
            for key, value in (model.get("textures") or {}).items():
                textures.setdefault(str(key), str(value))
            if elements is None and isinstance(model.get("elements"), list):
                elements = model["elements"]

        def lookup(value: str | None) -> str | None:
            for _ in range(8):
                if not value or not value.startswith("#"):
                    break
                value = textures.get(value[1:])
            return value if value and not value.startswith("#") else None

        refs: list[str | None] = [None] * 6
        tints = [-1] * 6
        if elements:
            best = [0.0] * 6
            for element in elements:
                if not isinstance(element, dict) or not isinstance(element.get("faces"), dict):
                    continue
                low = element.get("from") or [0, 0, 0]
                high = element.get("to") or [16, 16, 16]
                try:
                    span = [abs(float(high[i]) - float(low[i])) for i in range(3)]
                except (TypeError, ValueError, IndexError):
                    continue
                for index, side in enumerate(SIDES):
                    face = element["faces"].get(side)
                    if not isinstance(face, dict):
                        continue
                    axis = index // 2
                    area = span[(axis + 1) % 3] * span[(axis + 2) % 3] + 1e-3
                    ref = lookup(str(face.get("texture", "")))
                    if ref and area > best[index]:
                        best[index] = area
                        refs[index] = ref
                        tints[index] = _tint(name) if isinstance(face.get("tintindex"), int) else -1
        fallback = (lookup(textures.get("particle")) or lookup(textures.get("all"))
                    or lookup(textures.get("cross")) or lookup(textures.get("texture")))
        if fallback is None and not chain:      # no model: a texture of that name
            for suffix in ("", "_side", "_top", "_front", "_still"):
                if self.layers.read(ns, f"textures/block/{name}{suffix}.png") is not None:
                    fallback = f"{ns}:block/{name}{suffix}"
                    break
        for index in range(6):
            if refs[index] is None and fallback:
                refs[index] = fallback
                if name in ("water", "bubble_column") or (not elements and ("leaves" in name or "grass" in name)):
                    tints[index] = _tint(name)
        return refs, tints


def block_atlas(layers: AssetLayers, block_ids: list[str],
                progress: Callable[[int, int], bool | None] | None = None) -> dict[str, Any]:
    """{tile, columns, rows, png, blocks: {id: {faces: [tile + 1 or 0] × 6, tints: [rgb or -1] × 6}}, missing}.
    progress(done, total) per block; returning False stops (ValueError)."""
    from PIL import Image

    faces = BlockFaces(layers)
    tiles: dict[str, int] = {}
    images: list[Any] = []
    blocks: dict[str, Any] = {}
    missing: list[str] = []
    for done, block_id in enumerate(block_ids, 1):
        refs, tints = faces.faces(block_id)
        numbers = []
        for ref in refs:
            if ref is None:
                numbers.append(0)
                continue
            if ref not in tiles:
                image = layers.texture(ref) if len(images) < MAX_TILES else None
                if image is None:
                    tiles[ref] = 0
                else:
                    images.append(image)
                    tiles[ref] = len(images)
            numbers.append(tiles[ref])
        if any(numbers):
            blocks[block_id] = {"faces": numbers, "tints": tints}
        else:
            missing.append(block_id)
        if progress is not None and progress(done, len(block_ids)) is False:
            raise ValueError("cancelled")
    size = max([16] + [min(MAX_TILE, image.size[0]) for image in images])
    columns = max(1, min(64, len(images)))
    rows = max(1, -(-len(images) // columns))
    atlas = Image.new("RGBA", (columns * size, rows * size), (0, 0, 0, 0))
    for index, image in enumerate(images):
        if image.size != (size, size):
            image = image.resize((size, size), Image.NEAREST)
        atlas.paste(image, ((index % columns) * size, (index // columns) * size))
    buffer = io.BytesIO()
    atlas.save(buffer, "PNG", optimize=True)
    return {"tile": size, "columns": columns, "rows": rows, "png": buffer.getvalue(), "blocks": blocks,
            "missing": missing}
