"""How each plugin relates to the website: required, optional, or unrelated."""
from __future__ import annotations

from typing import Any

REQUIRED = {
    "MatrixChatBridge": "网页与服务器之间的全部请求（本项目插件）",
    "AuthMe": "网页登录（游戏密码）、修改密码",
    "PlaceholderAPI": "账号信息里的变量、离线玩家变量解析",
}
OPTIONAL = {
    "SkinsRestorer": "皮肤组件、服务器皮肤库",
    "OpenInv": "查看离线玩家的背包",
    "dynmap": "地图组件",
    "Slimefun": "背包里 Slimefun 背包的内容",
    "ItemsAdder": "物品图标（读取它生成的资源包）",
    "Oraxen": "物品图标（读取它生成的资源包）",
    "Nexo": "物品图标（读取它生成的资源包）",
    "CraftEngine": "物品图标（读取它生成的资源包）",
    "ModelEngine": "物品图标（读取它生成的资源包）",
    "Residence": "账号信息里的领地变量",
    "XConomy": "账号信息里的余额变量",
    "ajLeaderboards": "排行榜组件",
    "ViaVersion": "服务器概况里的兼容客户端版本范围",
    "ViaBackwards": "服务器概况里的兼容客户端版本范围（更旧的客户端）",
    "ViaRewind": "服务器概况里的兼容客户端版本范围（1.7–1.8 客户端）",
    "ViaRewind-Legacy-Support": "服务器概况里的跨版本信息",
    "ProtocolSupport": "服务器概况里的跨版本信息",
    "Geyser-Spigot": "服务器概况里的跨版本信息（基岩版）",
    "floodgate": "服务器概况里的跨版本信息（基岩版）",
}
CATEGORY_NAMES = {"required": "网页必选", "optional": "网页可选", "unrelated": "与网页无关"}


def classify(plugin: dict[str, Any], placeholder_plugins: set[str]) -> tuple[str, str]:
    """(category, what the website uses it for)."""
    name = str(plugin.get("name", ""))
    if name in REQUIRED:
        return "required", REQUIRED[name]
    if name in OPTIONAL:
        return "optional", OPTIONAL[name]
    if name in placeholder_plugins:
        return "optional", "账号信息里的变量（player_info.integrations）"
    depends = {str(d).casefold() for d in [*(plugin.get("depend") or []), *(plugin.get("softDepend") or [])]}
    if "dynmap" in depends and name != "MatrixChatBridge":
        return "optional", "dynmap 联动（领地、标记等图层显示在地图组件里）"
    return "unrelated", ""


def dynmap_addons(plugins: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plugins that hook into dynmap (Dynmap-Residence, Dynmap-WorldGuard…)."""
    result = []
    for plugin in plugins:
        if plugin.get("name") in {"dynmap", "MatrixChatBridge"}:  # the bridge only reports dynmap's version
            continue
        depends = {str(d).casefold() for d in [*(plugin.get("depend") or []), *(plugin.get("softDepend") or [])]}
        if "dynmap" in depends:
            result.append({"name": plugin.get("name"), "version": plugin.get("version"),
                           "enabled": bool(plugin.get("enabled"))})
    return result
