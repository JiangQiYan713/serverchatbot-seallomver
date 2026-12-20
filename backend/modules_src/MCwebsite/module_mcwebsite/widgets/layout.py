"""Page layout ("组件箱"): tabs, and where each widget sits on the grid.

The page is a grid of square cells, COLUMNS per row. Every tab holds its own
widgets; a widget sits in at most one tab, at (x, y) with size (w, h) in
cells. Widgets never overlap: a saved layout that has overlaps (an old
browser, a widget that grew to its minimum size) is repaired by pushing the
later widget down, the same rule the browser uses while dragging.

    {"tabs": [{"id": "home", "name": "首页", "hidden": false,
               "widgets": [{"id": "server", "x": 0, "y": 0, "w": 4, "h": 3,
                            "gap": null}],
               "order": ["server"]}],  # optional (2.11.0-beta.3): the order on phones
     "gap": true,              # space between a card and its grid lines
     "share": {"hidden": false}}  # the file sharing tab, always last
"""
from __future__ import annotations

import re
from typing import Any, Iterable

COLUMNS = 10
MAX_ROWS = 400
MAX_TABS = 12
MAX_TAB_NAME = 16
_TAB_ID = re.compile(r"[A-Za-z0-9_-]{1,16}")


def default_layout() -> dict[str, Any]:
    """New accounts: one tab (首页) with the server overview."""
    return {
        "tabs": [{"id": "home", "name": "首页", "hidden": False,
                  "widgets": [{"id": "server", "x": 0, "y": 0, "w": 4, "h": 3, "gap": None},
                              {"id": "sessions", "x": 4, "y": 0, "w": 4, "h": 4, "gap": None}]}],
        "gap": True,
        "share": {"hidden": False},
    }


def _int(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value)


def overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def resolve(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Places items in (y, x) order; an item that would overlap an already
    placed one moves down until it fits."""
    placed: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda i: (i["y"], i["x"])):
        while any(overlaps(item, other) for other in placed) and item["y"] < MAX_ROWS:
            item["y"] = min(o["y"] + o["h"] for o in placed if overlaps(item, o))
        placed.append(item)
    return placed


def clean_widget(raw: Any, sizes: dict[str, tuple[int, int, int, int]]) -> dict[str, Any] | None:
    """One widget placement, clamped to its minimum size and the grid."""
    if not isinstance(raw, dict) or str(raw.get("id", "")) not in sizes:
        return None
    widget_id = str(raw["id"])
    min_w, min_h, default_w, default_h = sizes[widget_id]
    w = max(min_w, min(COLUMNS, _int(raw.get("w"), default_w)))
    h = max(min_h, min(MAX_ROWS, _int(raw.get("h"), default_h)))
    x = max(0, min(COLUMNS - w, _int(raw.get("x"), 0)))
    y = max(0, min(MAX_ROWS, _int(raw.get("y"), 0)))
    gap = raw.get("gap") if isinstance(raw.get("gap"), bool) else None
    return {"id": widget_id, "x": x, "y": y, "w": w, "h": h, "gap": gap}


def normalise_layout(raw: Any, sizes: dict[str, tuple[int, int, int, int]],
                     keep_hidden: Iterable[str] = ()) -> dict[str, Any]:
    """A valid layout from what the browser sent (or what was stored).

    ``sizes`` holds the widgets this role may see: id → (min w, min h,
    default w, default h). Placements of widgets in ``keep_hidden`` (known
    widgets the role cannot see right now) are kept as they are, so an
    owner who loses OP for a while gets the layout back later.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("tabs"), list):
        return default_layout()
    keep_hidden = set(keep_hidden)
    tabs: list[dict[str, Any]] = []
    seen_tabs: set[str] = set()
    used: set[str] = set()
    for tab in raw["tabs"][:MAX_TABS]:
        if not isinstance(tab, dict):
            continue
        tab_id = str(tab.get("id", ""))
        if not _TAB_ID.fullmatch(tab_id) or tab_id in seen_tabs or tab_id == "share":
            continue
        name = " ".join(str(tab.get("name", "")).split())[:MAX_TAB_NAME] or "未命名"
        seen_tabs.add(tab_id)
        visible: list[dict[str, Any]] = []
        parked: list[dict[str, Any]] = []
        for item in tab.get("widgets") or []:
            widget_id = str((item or {}).get("id", "")) if isinstance(item, dict) else ""
            if widget_id in used:
                continue  # a widget belongs to one tab only
            if widget_id in keep_hidden:
                parked.append({k: item[k] for k in ("id", "x", "y", "w", "h", "gap") if k in item})
                used.add(widget_id)
                continue
            cleaned = clean_widget(item, sizes)
            if cleaned is not None:
                used.add(widget_id)
                visible.append(cleaned)
        entry = {"id": tab_id, "name": name, "hidden": tab.get("hidden") is True, "widgets": resolve(visible) + parked}
        # 2.11.0-beta.3: phones show the widgets in one column; set there, this order leaves the grid alone
        if isinstance(tab.get("order"), list):
            present = {w["id"] for w in entry["widgets"]}
            entry["order"] = list(dict.fromkeys(str(i) for i in tab["order"] if str(i) in present))
        tabs.append(entry)
    if not tabs:
        return default_layout()
    share = raw.get("share") if isinstance(raw.get("share"), dict) else {}
    return {"tabs": tabs, "gap": raw.get("gap") is not False, "share": {"hidden": share.get("hidden") is True}}

