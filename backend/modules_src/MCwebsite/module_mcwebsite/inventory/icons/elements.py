"""Draws a model's elements the way the game shows them in an inventory slot:
every face of every element (element rotation, UV, face rotation, tints),
turned by the model's display.gui transform, projected orthographically and
painted back to front. Furniture and other multi-part models look right,
not only full blocks."""
from __future__ import annotations

import math
from typing import Any, Callable

ICON_SIZE = 64


SUPERSAMPLE = 2


DEFAULT_GUI = {"rotation": [30, 225, 0], "translation": [0, 0, 0], "scale": [0.625, 0.625, 0.625]}


FOLIAGE = 0x79C05A


Vec = tuple[float, float, float]


def _vec(value: Any, default: Vec) -> Vec:
    if isinstance(value, list) and len(value) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
        return float(value[0]), float(value[1]), float(value[2])
    return default


def _rotate_axis(v: Vec, axis: str, degrees: float) -> Vec:
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    x, y, z = v
    if axis == "x":
        return x, y * c - z * s, y * s + z * c
    if axis == "y":
        return x * c + z * s, y, -x * s + z * c
    return x * c - y * s, x * s + y * c, z


def _gui_transform(gui: Any) -> Callable[[Vec], Vec]:
    """translate · Rx · Ry · Rz · scale, around the model's centre (8, 8, 8)."""
    gui = gui if isinstance(gui, dict) else DEFAULT_GUI
    rx, ry, rz = _vec(gui.get("rotation"), (0.0, 0.0, 0.0))
    tx, ty, tz = _vec(gui.get("translation"), (0.0, 0.0, 0.0))
    sx, sy, sz = _vec(gui.get("scale"), (1.0, 1.0, 1.0))
    tx, ty, tz = (max(-80.0, min(80.0, t)) for t in (tx, ty, tz))

    def apply(v: Vec) -> Vec:
        p = ((v[0] - 8) * sx, (v[1] - 8) * sy, (v[2] - 8) * sz)
        p = _rotate_axis(_rotate_axis(_rotate_axis(p, "z", rz), "y", ry), "x", rx)
        return p[0] + tx, p[1] + ty, p[2] + tz

    return apply


def _rotate_normal(gui: Any) -> Callable[[Vec], Vec]:
    gui = gui if isinstance(gui, dict) else DEFAULT_GUI
    rx, ry, rz = _vec(gui.get("rotation"), (0.0, 0.0, 0.0))
    return lambda n: _rotate_axis(_rotate_axis(_rotate_axis(n, "z", rz), "y", ry), "x", rx)


def _element_rotation(element: dict[str, Any]) -> Callable[[Vec], Vec]:
    rotation = element.get("rotation")
    if not isinstance(rotation, dict):
        return lambda v: v
    axis = str(rotation.get("axis", "y"))
    angle = rotation.get("angle", 0)
    if axis not in {"x", "y", "z"} or not isinstance(angle, (int, float)) or isinstance(angle, bool) or not angle:
        return lambda v: v
    origin = _vec(rotation.get("origin"), (8.0, 8.0, 8.0))
    rescale = 1.0
    if rotation.get("rescale") is True and abs(math.cos(math.radians(angle))) > 1e-6:
        rescale = 1 / math.cos(math.radians(angle))

    def apply(v: Vec) -> Vec:
        p = [v[0] - origin[0], v[1] - origin[1], v[2] - origin[2]]
        for index, name in enumerate("xyz"):
            if name != axis:
                p[index] *= rescale
        r = _rotate_axis((p[0], p[1], p[2]), axis, float(angle))
        return r[0] + origin[0], r[1] + origin[1], r[2] + origin[2]

    return apply


# Each face as (top-left, top-right, bottom-left) corners of its texture,
# seen from outside, and its outward normal; f = from, t = to.
FACES: dict[str, tuple[Callable[[Vec, Vec], tuple[Vec, Vec, Vec]], Vec]] = {
    "north": (lambda f, t: ((t[0], t[1], f[2]), (f[0], t[1], f[2]), (t[0], f[1], f[2])), (0.0, 0.0, -1.0)),
    "south": (lambda f, t: ((f[0], t[1], t[2]), (t[0], t[1], t[2]), (f[0], f[1], t[2])), (0.0, 0.0, 1.0)),
    "east": (lambda f, t: ((t[0], t[1], t[2]), (t[0], t[1], f[2]), (t[0], f[1], t[2])), (1.0, 0.0, 0.0)),
    "west": (lambda f, t: ((f[0], t[1], f[2]), (f[0], t[1], t[2]), (f[0], f[1], f[2])), (-1.0, 0.0, 0.0)),
    "up": (lambda f, t: ((f[0], t[1], f[2]), (t[0], t[1], f[2]), (f[0], t[1], t[2])), (0.0, 1.0, 0.0)),
    "down": (lambda f, t: ((f[0], f[1], t[2]), (t[0], f[1], t[2]), (f[0], f[1], f[2])), (0.0, -1.0, 0.0)),
}


def _default_uv(face: str, f: Vec, t: Vec) -> tuple[float, float, float, float]:
    if face == "north":
        return 16 - t[0], 16 - t[1], 16 - f[0], 16 - f[1]
    if face == "south":
        return f[0], 16 - t[1], t[0], 16 - f[1]
    if face == "east":
        return 16 - t[2], 16 - t[1], 16 - f[2], 16 - f[1]
    if face == "west":
        return f[2], 16 - t[1], t[2], 16 - f[1]
    if face == "up":
        return f[0], f[2], t[0], t[2]
    return f[0], 16 - t[2], t[0], 16 - f[2]


def _face_image(texture: Any, uv: tuple[float, float, float, float], rotation: int) -> Any:
    from PIL import Image

    width, height = texture.size
    u1, v1, u2, v2 = uv
    left, right = sorted((u1 * width / 16, u2 * width / 16))
    top, bottom = sorted((v1 * height / 16, v2 * height / 16))
    box = (max(0, math.floor(left + 1e-6)), max(0, math.floor(top + 1e-6)),
           min(width, max(math.ceil(right - 1e-6), math.floor(left + 1e-6) + 1)),
           min(height, max(math.ceil(bottom - 1e-6), math.floor(top + 1e-6) + 1)))
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    image = texture.crop(box)
    if u1 > u2:
        image = image.transpose(Image.FLIP_LEFT_RIGHT)
    if v1 > v2:
        image = image.transpose(Image.FLIP_TOP_BOTTOM)
    if rotation % 360:
        image = image.rotate(-(rotation % 360), expand=True)
    return image


def _brightness(normal: Vec) -> float:
    # Top brightest, the left side lighter than the right, like the game's GUI lighting.
    return max(0.45, min(1.0, 0.787 + 0.246 * normal[1] - 0.141 * normal[0]))


def render_elements(elements: list[Any], texture_of: Callable[[str], Any], gui: Any,
                    tints: dict[int, int], default_tint: int | None = FOLIAGE) -> Any:
    from PIL import Image

    from .render import _paste_face, _shade, _tint

    transform = _gui_transform(gui)
    turn = _rotate_normal(gui)
    size = ICON_SIZE * SUPERSAMPLE
    pixel = size / 16

    def screen(p: Vec) -> tuple[float, float]:
        return (8 + p[0]) * pixel, (8 - p[1]) * pixel

    faces = []
    for order, element in enumerate(elements):
        if not isinstance(element, dict):
            continue
        f = _vec(element.get("from"), (0.0, 0.0, 0.0))
        t = _vec(element.get("to"), (16.0, 16.0, 16.0))
        f, t = (min(f[0], t[0]), min(f[1], t[1]), min(f[2], t[2])), (max(f[0], t[0]), max(f[1], t[1]), max(f[2], t[2]))
        rotate = _element_rotation(element)
        rotation = element.get("rotation") if isinstance(element.get("rotation"), dict) else None
        shade = element.get("shade") is not False
        for name, info in (element.get("faces") or {}).items() if isinstance(element.get("faces"), dict) else []:
            if name not in FACES or not isinstance(info, dict):
                continue
            corners_of, normal = FACES[name]
            corners = [transform(rotate(c)) for c in corners_of(f, t)]
            if rotation:
                axis = str(rotation.get("axis", "y"))
                angle = rotation.get("angle", 0)
                if axis in {"x", "y", "z"} and isinstance(angle, (int, float)):
                    normal = _rotate_axis(normal, axis, float(angle))
            normal = turn(normal)
            if normal[2] <= 1e-4:  # facing away
                continue
            raw = info.get("uv")
            uv = tuple(float(v) for v in raw) if isinstance(raw, list) and len(raw) == 4 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw) else _default_uv(name, f, t)
            rotation_deg = info.get("rotation", 0)
            rotation_deg = int(rotation_deg) if isinstance(rotation_deg, (int, float)) and not isinstance(rotation_deg, bool) else 0
            depth = (corners[1][2] + corners[2][2]) / 2  # the face's centre
            faces.append((depth, order, info, uv, rotation_deg, corners, normal, shade))
    if not faces:
        return None
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cache: dict[str, Any] = {}
    for _, _, info, uv, rotation_deg, corners, normal, shade in sorted(faces, key=lambda item: (item[0], item[1])):
        reference = str(info.get("texture", ""))
        if reference not in cache:
            cache[reference] = texture_of(reference)
        texture = cache[reference]
        if texture is None:
            continue
        image = _face_image(texture, uv, rotation_deg)
        if image is None:
            continue
        index = info.get("tintindex")
        if isinstance(index, int) and not isinstance(index, bool) and index >= 0:
            rgb = tints.get(index, default_tint)
            if rgb is not None:
                image = _tint(image, ((rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255))
        if shade:
            image = _shade(image, _brightness(normal))
        _paste_face(canvas, image, screen(corners[0]), screen(corners[1]), screen(corners[2]))
    return canvas.resize((ICON_SIZE, ICON_SIZE), Image.BOX)
