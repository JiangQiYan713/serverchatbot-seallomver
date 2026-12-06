"""Which model an item shows: 1.21.4+ item definitions, pre-1.21.4 CustomModelData overrides."""
from __future__ import annotations

from typing import Any

MAX_MODEL_DEPTH = 16


def _pick_definition(node: Any, cmd: float | None, depth: int = 0) -> str | None:
    """The model reference an items/*.json "model" node shows."""
    found = pick_model(node, cmd, depth)
    return found[0] if found else None


def pick_model(node: Any, cmd: float | None, depth: int = 0) -> tuple[str, list[Any]] | None:
    """(model reference, tint sources) an items/*.json "model" node shows by
    default, choosing custom_model_data ranges by ``cmd``."""
    if not isinstance(node, dict) or depth > MAX_MODEL_DEPTH:
        return None
    kind = str(node.get("type", "")).removeprefix("minecraft:")
    if kind == "model":
        model = node.get("model")
        tints = node.get("tints") if isinstance(node.get("tints"), list) else []
        return (str(model), tints) if isinstance(model, str) else None
    if kind == "range_dispatch":
        entries = [e for e in node.get("entries") or [] if isinstance(e, dict) and _number(e.get("threshold")) is not None]
        if str(node.get("property", "")).removeprefix("minecraft:") == "custom_model_data":
            value = cmd if cmd is not None else 0.0
            chosen = None
            for entry in sorted(entries, key=lambda e: _number(e.get("threshold"))):
                if _number(entry.get("threshold")) <= value:
                    chosen = entry
            if chosen is not None:
                return pick_model(chosen.get("model"), cmd, depth + 1)
        if "fallback" in node:
            return pick_model(node.get("fallback"), cmd, depth + 1)
        return pick_model(entries[0].get("model"), cmd, depth + 1) if entries else None
    if kind == "select":
        if "fallback" in node:
            return pick_model(node.get("fallback"), cmd, depth + 1)
        cases = [c for c in node.get("cases") or [] if isinstance(c, dict)]
        return pick_model(cases[0].get("model"), cmd, depth + 1) if cases else None
    if kind == "condition":
        return pick_model(node.get("on_false"), cmd, depth + 1)
    if kind == "composite":
        for child in node.get("models") or []:
            found = pick_model(child, cmd, depth + 1)
            if found:
                return found
        return None
    if kind == "special":
        base = node.get("base")
        return (str(base), []) if isinstance(base, str) else None
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def tint_color(source: Any, color: int | None) -> int | None:
    """The RGB a tint source gives (None = no tint). ``color`` is the item's
    own colour (dye, potion, firework star) when it has one."""
    if isinstance(source, bool):
        return None
    if isinstance(source, int):
        return source & 0xFFFFFF
    if not isinstance(source, dict):
        return None
    kind = str(source.get("type", "")).removeprefix("minecraft:")
    default = source.get("default")
    default = default & 0xFFFFFF if isinstance(default, int) and not isinstance(default, bool) else None
    if kind == "constant":
        value = source.get("value")
        return value & 0xFFFFFF if isinstance(value, int) and not isinstance(value, bool) else None
    if kind in {"dye", "potion", "firework", "map_color"}:
        if color is not None:
            return color
        return default
    if kind == "grass":
        return 0x79C05A
    if kind == "custom_model_data" or kind == "team":
        return default
    return default
