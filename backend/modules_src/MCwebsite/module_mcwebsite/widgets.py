"""Widget catalogue and per-account widget settings."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .store import rank


@dataclass(frozen=True, slots=True)
class Widget:
    id: str
    title: str
    tier: str               # guest / player / op / owner: lowest role that may see it
    requires: str = ""      # plugin that must be installed (integrations), if any
    description: str = ""


WIDGETS: tuple[Widget, ...] = (
    Widget("server", "服务器概况", "guest", description="在线人数、版本"),
    Widget("account", "账号信息", "player", description="UUID、Matrix 绑定、在线状态、变量"),
    Widget("skin", "皮肤", "player", description="当前皮肤预览与下载"),
    Widget("map", "地图", "player", requires="dynmap", description="dynmap 网页地图"),
    Widget("online", "在线玩家", "op", description="在线玩家、延迟、TPS"),
    Widget("plugins", "插件检测", "op", description="各服务器已安装的联动插件"),
    Widget("site", "网站状态", "owner", description="会话、登录记录、HTTPS 证书"),
)
BY_ID = {widget.id: widget for widget in WIDGETS}
THEMES = ("auto", "light", "dark")


def allowed(widget: Widget, role: str) -> bool:
    return rank(role) >= rank(widget.tier)


def available(role: str, integrations: dict[str, Any], dynmap_url: str) -> list[Widget]:
    result = []
    for widget in WIDGETS:
        if not allowed(widget, role):
            continue
        if widget.requires and not integrations.get(widget.requires):
            continue
        if widget.id == "map" and not dynmap_url:
            continue
        result.append(widget)
    return result


def normalise_settings(raw: Any, visible: list[Widget]) -> dict[str, Any]:
    """Keeps only known widgets the role may see, in the saved order, and
    appends newly available ones (enabled) at the end."""
    raw = raw if isinstance(raw, dict) else {}
    visible_ids = [w.id for w in visible]
    order: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw.get("widgets") or []:
        if not isinstance(item, dict):
            continue
        widget_id = str(item.get("id", ""))
        if widget_id in visible_ids and widget_id not in seen:
            seen.add(widget_id)
            order.append({"id": widget_id, "enabled": item.get("enabled") is not False})
    for widget_id in visible_ids:
        if widget_id not in seen:
            order.append({"id": widget_id, "enabled": True})
    theme = raw.get("theme") if raw.get("theme") in THEMES else "auto"
    return {"widgets": order, "theme": theme}


def merge_saved(previous: Any, update: Any) -> dict[str, Any]:
    """Saving from a lower role must not drop the settings of widgets that
    only a higher role sees (e.g. an owner who lost OP for a while)."""
    previous = previous if isinstance(previous, dict) else {}
    update = update if isinstance(update, dict) else {}
    updated_ids = {str(item.get("id")) for item in update.get("widgets") or [] if isinstance(item, dict)}
    kept = [
        item for item in previous.get("widgets") or []
        if isinstance(item, dict) and str(item.get("id")) in BY_ID and str(item.get("id")) not in updated_ids
    ]
    widgets = [
        {"id": str(item.get("id")), "enabled": item.get("enabled") is not False}
        for item in update.get("widgets") or []
        if isinstance(item, dict) and str(item.get("id")) in BY_ID
    ][: len(WIDGETS)]
    return {
        "widgets": widgets + kept,
        "theme": update.get("theme") if update.get("theme") in THEMES else previous.get("theme", "auto"),
    }
