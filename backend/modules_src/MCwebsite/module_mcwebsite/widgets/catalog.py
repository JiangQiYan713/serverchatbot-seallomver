"""Widget catalogue and per-account widget settings."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..core.records import rank
from .layout import normalise_layout, resolve


@dataclass(frozen=True, slots=True)
class Widget:
    id: str
    title: str
    tier: str               # guest / player / op / owner: lowest role that may see it
    requires: str = ""      # plugin that must be installed (integrations), if any
    description: str = ""
    # Management parts inside a widget for roles above its tier ("op" / "owner"),
    # shown as the tag on its title bar (含OP功能 / 仅OP可见-含Owner功能 …).
    extras: tuple[str, ...] = ()
    # Size on the page grid (cells; 10 per row): minimum and default.
    min_w: int = 3
    min_h: int = 2
    w: int = 4
    h: int = 3
    # 2.12.0-beta.4: split out of this (older) widget; a saved layout with the old one gets this one once, below it
    split_from: str = ""


WIDGETS: tuple[Widget, ...] = (
    Widget("server", "服务器概况", "guest", description="在线人数、版本；OP 还能看到历史注册服务器", extras=("op",), min_w=3, min_h=2, w=4, h=3),
    Widget("sessions", "会话管理", "guest", description="退出当前账号、其它设备的登录、owner 提权",
           extras=("owner",), min_w=2, min_h=2, w=4, h=4),
    Widget("account", "账号信息", "player", description="UUID、Matrix 绑定、在线状态、变量",
           min_w=2, min_h=3, w=4, h=5),
    Widget("skin", "皮肤", "player", requires="SkinsRestorer",
           description="3D 皮肤预览（动作 / 旋转）、副本库、服务器皮肤库", extras=("op",), min_w=3, min_h=4, w=4, h=5),
    Widget("inventory", "我的背包", "player", description="背包、盔甲、副手、末影箱、潜影盒与 Slimefun 背包内容",
           min_w=3, min_h=4, w=5, h=5),
    Widget("security", "账号安全", "player", requires="AuthMe", description="修改 AuthMe 密码、我的敏感操作记录",
           min_w=3, min_h=3, w=4, h=4),
    Widget("css", "自定义 CSS", "player", description="我的 CSS、公共 CSS 库（浅色 / 深色 / 其它）",
           extras=("op",), min_w=3, min_h=3, w=5, h=5),
    Widget("feedback", "用户反馈", "player", description="后台与插件版本、前往 GitHub 反馈问题",
           extras=("op",), min_w=2, min_h=2, w=4, h=3),
    Widget("map", "地图", "player", description="嵌入 dynmap 网页地图（可拖动缩放），按服务器切换；Residence 领地列表，点“传送”定位到领地",
           extras=("op",), min_w=3, min_h=3, w=6, h=5),
    Widget("leaderboard", "排行榜", "guest",
           description="网页排行（代币等）、各服务器 ajLeaderboards 和跑酷的排行榜：前几名、我的名次、完整榜单", extras=("op",), min_w=3, min_h=3, w=5, h=5),
    Widget("online", "在线玩家", "op", description="在线玩家、延迟、TPS", min_w=3, min_h=2, w=4, h=4),
    Widget("inventories", "玩家背包", "op", description="查看任意玩家的背包和末影箱（离线玩家需要 OpenInv）",
           min_w=3, min_h=4, w=5, h=6),
    Widget("admin", "管理员", "owner", requires="AuthMe", description="不需要旧密码，直接修改玩家的 AuthMe 密码（只有已提权的 owner）",
           min_w=2, min_h=3, w=4, h=4),
    Widget("audit", "敏感操作记录", "op", description="全部敏感操作记录（owner 可以删除）",
           extras=("owner",), min_w=2, min_h=3, w=6, h=5),
    Widget("site", "网站状态", "owner", description="会话、登录记录、HTTPS 证书", min_w=3, min_h=3, w=4, h=4),
)
BY_ID = {widget.id: widget for widget in WIDGETS}

# What each widget needs, shown to OPs in 组件箱 (the "依赖" button on a
# widget's title bar): backend modules, plugins that at least one connected MC
# server must have (MatrixChatBridge = this project's plugin), optional ones.
_BRIDGE = "MatrixChatBridge"
DEPENDENCIES: dict[str, dict[str, tuple[str, ...]]] = {
    "server": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,), "optional": ("ViaVersion",)},
    "sessions": {"modules": ("MCwebsite",)},
    "account": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,), "optional": ("PlaceholderAPI",)},
    "skin": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE, "SkinsRestorer")},
    "inventory": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,), "optional": ("OpenInv", "Slimefun")},
    "security": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE, "AuthMe")},
    "css": {"modules": ("MCwebsite",)},
    "feedback": {"modules": ("MCwebsite",)},
    "map": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,), "optional": ("dynmap", "Residence")},
    "leaderboard": {"modules": ("MCwebsite",), "optional": (_BRIDGE, "ajLeaderboards", "Parkour")},
    "online": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,)},
    "inventories": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE,), "optional": ("OpenInv", "Slimefun")},
    "admin": {"modules": ("MCwebsite", "MCserver"), "plugins": (_BRIDGE, "AuthMe")},
    "audit": {"modules": ("MCwebsite",)},
    "site": {"modules": ("MCwebsite",)},
}


def dependencies(widget_id: str, extra: dict[str, Any] | None = None) -> dict[str, list[str]]:
    raw = extra if extra is not None else DEPENDENCIES.get(widget_id, {"modules": ("MCwebsite",)})
    return {key: [str(item) for item in raw.get(key, ())] for key in ("modules", "plugins", "optional")}
THEMES = ("auto", "light", "dark")
POSES = ("stand", "idle", "walk", "run", "sneak", "sit", "lie", "wave", "fly")
VIEWER_DEFAULTS: dict[str, Any] = {
    "background": "#2b3038",   # colour picked in the viewer's settings
    "brightness": 100,         # % applied to that colour, 0–200
    "lightAzimuth": 45,        # degrees around the player, 0–359
    "lightElevation": 35,      # degrees above the horizon, -90–90
    "lightIntensity": 100,     # %, 0–300
    "outerLayer": True,        # hat / jacket / sleeves / pants layer
    "model": "auto",           # auto (the copy's own) / classic / slim
    "rotate": True,
    "rotateDirection": 1,      # 1 = anticlockwise seen from above, -1 = clockwise
    "rotateSpeed": 60,         # %, 10–300
    "pose": "idle",            # POSES
    "animationSpeed": 100,     # %, 10–300
}
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
CSS_CHOICE = re.compile(r"slot:[123]|none|private|public:\d{1,9}")


def normalise_viewer(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    result = dict(VIEWER_DEFAULTS)
    if isinstance(raw.get("background"), str) and _COLOUR.fullmatch(raw["background"]):
        result["background"] = raw["background"].lower()
    for key, low, high in (("brightness", 0, 200), ("lightAzimuth", 0, 359),
                           ("lightElevation", -90, 90), ("lightIntensity", 0, 300),
                           ("rotateSpeed", 10, 300), ("animationSpeed", 10, 300)):
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result[key] = int(min(high, max(low, value)))
    for key in ("outerLayer", "rotate"):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    if raw.get("model") in {"auto", "classic", "slim"}:
        result["model"] = raw["model"]
    if raw.get("rotateDirection") in (1, -1):
        result["rotateDirection"] = raw["rotateDirection"]
    if raw.get("pose") in POSES:
        result["pose"] = raw["pose"]
    return result


def allowed(widget: Widget, role: str) -> bool:
    return rank(role) >= rank(widget.tier)


def available(role: str, integrations: dict[str, Any], dynmap: bool, *, css: bool = True,
              leaderboard: str | None = "guest", birthday: bool = True) -> list[Widget]:
    """``leaderboard``: lowest role that sees the leaderboard widget, None = turned off."""
    result = []
    for widget in WIDGETS:
        if not allowed(widget, role):
            continue
        if widget.id == "leaderboard" and (leaderboard is None or rank(role) < rank(leaderboard)):
            continue
        if widget.requires and not integrations.get(widget.requires):
            continue
        if widget.id == "css" and not css:
            continue
        result.append(widget)
    return result


def sizes(widgets: list[Widget]) -> dict[str, tuple[int, int, int, int]]:
    return {w.id: (w.min_w, w.min_h, w.w, w.h) for w in widgets}


def _css_choice(raw: Any) -> str:
    return raw if isinstance(raw, str) and CSS_CHOICE.fullmatch(raw) else "private"


_WIDGET_ID = re.compile(r"[a-z][a-z0-9_]{0,31}")


def _parkable(*layouts: Any, visible: list[Widget]) -> list[str]:
    """Widgets placed in these layouts that this role cannot see now: built-in
    ones of a higher role, and those of a module that is not loaded at the
    moment (jcoin…). Their placements are kept for later."""
    ids = set(BY_ID)
    for layout in layouts:
        if isinstance(layout, dict):
            for tab in layout.get("tabs") or []:
                for item in (tab.get("widgets") or []) if isinstance(tab, dict) else []:
                    if isinstance(item, dict) and _WIDGET_ID.fullmatch(str(item.get("id", ""))):
                        ids.add(str(item["id"]))
    visible_ids = {w.id for w in visible}
    return sorted(ids - visible_ids)


PREF_KEY = re.compile(r"[a-zA-Z][a-zA-Z0-9_.:-]{0,47}")
PREF_LIMIT = 64


def normalise_prefs(raw: Any) -> dict[str, Any]:
    """Small remembered choices of widgets (the server tab last opened, …): short strings / bools / ints."""
    result: dict[str, Any] = {}
    if not isinstance(raw, dict):
        return result
    for key, value in raw.items():
        if len(result) >= PREF_LIMIT or not isinstance(key, str) or not PREF_KEY.fullmatch(key):
            continue
        if isinstance(value, bool) or (isinstance(value, int) and abs(value) < 2**31):
            result[key] = value
        elif isinstance(value, str) and len(value) <= 200:
            result[key] = value
    return result


def normalise_settings(raw: Any, visible: list[Widget]) -> dict[str, Any]:
    """The settings the browser gets: theme, 3D viewer, page layout (only
    widgets this role may see), which CSS is in use."""
    raw = raw if isinstance(raw, dict) else {}
    hidden = _parkable(raw.get("layout"), visible=visible)
    layout = normalise_layout(raw.get("layout"), sizes(visible), keep_hidden=hidden)
    for tab in layout["tabs"]:
        tab["widgets"] = [item for item in tab["widgets"] if item["id"] not in hidden]
    _place_sessions(raw, layout, visible)
    _place_splits(raw, layout, visible)
    # 2.0.0-alpha.2: the theme is chosen with the built-in looks of the CSS library
    return {"theme": "auto", "viewer": normalise_viewer(raw.get("viewer")), "layout": layout,
            "css": _css_choice(raw.get("css")), "prefs": normalise_prefs(raw.get("prefs"))}


def merge_saved(previous: Any, update: Any, visible: list[Widget]) -> dict[str, Any]:
    """What gets stored. Saving from a lower role must not drop where the
    widgets only a higher role sees were placed (e.g. an owner who lost OP
    for a while): those placements are copied from the previous layout."""
    previous = previous if isinstance(previous, dict) else {}
    update = update if isinstance(update, dict) else {}
    hidden = _parkable(previous.get("layout"), update.get("layout"), visible=visible)
    raw_layout = update.get("layout") if isinstance(update.get("layout"), dict) else None
    if raw_layout is None:
        layout = previous.get("layout")
    else:
        raw_layout = {**raw_layout, "tabs": [dict(t) for t in raw_layout.get("tabs") or [] if isinstance(t, dict)]}
        old = previous.get("layout") if isinstance(previous.get("layout"), dict) else {}
        for old_tab in old.get("tabs") or []:
            parked = [i for i in old_tab.get("widgets") or [] if isinstance(i, dict) and i.get("id") in hidden]
            if not parked:
                continue
            target = next((t for t in raw_layout["tabs"] if t.get("id") == old_tab.get("id")), None)
            if target is None and raw_layout["tabs"]:
                target = raw_layout["tabs"][0]
            if target is not None:
                target["widgets"] = [*(target.get("widgets") or []), *parked]
        layout = raw_layout
        old_layout = previous.get("layout")
        if isinstance(old_layout, dict) and "gap" in old_layout:
            # the global gap is set in the CSS widget (2.0.0-alpha.2), not by the design editor
            layout = {**layout, "gap": old_layout["gap"]}
    return {
        # the theme and the CSS slot in use are changed only by the CSS routes (a page
        # that was open for a while must not put back what it loaded)
        "theme": previous.get("theme", "auto") if previous.get("theme") in THEMES else "auto",
        "viewer": normalise_viewer(update.get("viewer", previous.get("viewer"))),
        "layout": normalise_layout(layout, sizes(visible), keep_hidden=hidden),
        "css": _css_choice(previous.get("css")),
        **({key: previous[key] for key in ("feedbackSeen", "cssSlots", "leaderboardFollow", "prefs") if key in previous}),
        # the 会话管理 widget was offered once (2.1.0); removing it afterwards is the player's choice
        "sessionsPlaced": True,
        # widgets split out of an older one were offered once (2.12.0-beta.4); the same goes for them
        "splitsPlaced": sorted(set(_list(previous.get("splitsPlaced"))) | {_split_key(w) for w in visible if w.split_from}),
    }


def _list(value: Any) -> list[str]:
    return [str(v) for v in value] if isinstance(value, list) else []


def _split_key(widget: Widget) -> str:
    return f"{widget.split_from}>{widget.id}"


def _place_splits(raw: dict[str, Any], layout: dict[str, Any], visible: list[Widget]) -> None:
    """2.12.0-beta.4: a widget split into several (团队-管理 → 团队-设置 / 公告 / 贡献库 / 贡献库记录): a layout that
    has the old one gets the new ones once, in their order below the old one in its tab (what was below moves down)."""
    done = set(_list(raw.get("splitsPlaced")))
    placed = {item["id"] for tab in layout["tabs"] for item in tab["widgets"]}
    groups: dict[str, list[Widget]] = {}
    for widget in visible:
        if widget.split_from and _split_key(widget) not in done and widget.id not in placed:
            groups.setdefault(widget.split_from, []).append(widget)
    for old_id, new in groups.items():
        for tab in layout["tabs"]:
            old = next((item for item in tab["widgets"] if item["id"] == old_id), None)
            if old is None:
                continue
            below = old["y"] + old["h"]
            height = sum(widget.h for widget in new)
            for item in tab["widgets"]:
                if item is not old and item["y"] >= below:
                    item["y"] += height
            for widget in new:
                tab["widgets"].append({"id": widget.id, "x": old["x"], "y": below, "w": max(widget.min_w, old["w"]),
                                       "h": widget.h, "gap": old.get("gap")})
                below += widget.h
            tab["widgets"][:] = resolve(tab["widgets"])
            if isinstance(tab.get("order"), list) and old_id in tab["order"]:     # the order on phones
                at = tab["order"].index(old_id) + 1
                tab["order"][at:at] = [widget.id for widget in new]
            break


def _place_sessions(raw: dict[str, Any], layout: dict[str, Any], visible: list[Widget]) -> None:
    """2.1.0: logging out moved from the design panel into the 会话管理 widget;
    it is put on the first tab once, below what is there."""
    if raw.get("sessionsPlaced") or not layout["tabs"] or "sessions" not in {w.id for w in visible}:
        return
    if any(item["id"] == "sessions" for tab in layout["tabs"] for item in tab["widgets"]):
        return
    tab = layout["tabs"][0]
    bottom = max((item["y"] + item["h"] for item in tab["widgets"]), default=0)
    tab["widgets"].append({"id": "sessions", "x": 0, "y": bottom, "w": 4, "h": 4, "gap": None})
