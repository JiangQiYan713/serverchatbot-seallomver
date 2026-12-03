"""Which model an item shows: 1.21.4+ item definitions, pre-1.21.4 CustomModelData overrides."""
from __future__ import annotations

from typing import Any

MAX_MODEL_DEPTH = 16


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
