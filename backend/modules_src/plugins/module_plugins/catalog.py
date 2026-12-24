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
    "ajLeaderboards": "排行榜组件里这台服务器的变量排行",
    "Parkour": "排行榜组件里这台服务器的跑酷排行（不需要 ajLeaderboards）",
    "ViaVersion": "服务器概况里的兼容客户端版本范围",
    "ViaBackwards": "服务器概况里的兼容客户端版本范围（更旧的客户端）",
    "ViaRewind": "服务器概况里的兼容客户端版本范围（1.7–1.8 客户端）",
    "ViaRewind-Legacy-Support": "服务器概况里的跨版本信息",
    "ProtocolSupport": "服务器概况里的跨版本信息",
    "Geyser-Spigot": "服务器概况里的跨版本信息（基岩版）",
    "floodgate": "服务器概况里的跨版本信息（基岩版）",
    "LuckPerms": "账号信息里的权限组",
}

# What is lost when no plugin of a group is installed (2.7.2), by the server's role. "network": one
# installed anywhere in the BungeeCord network (or on any server) is enough for the website.
FEATURES: dict[str, list[dict[str, Any]]] = {
    "proxy": [
        {"plugins": ["LuckPerms"], "feature": "跨服聊天里的权限组前缀、账号信息里代理的权限组"},
    ],
    "server": [
        {"plugins": ["SkinsRestorer"], "feature": "皮肤组件（应用皮肤）、服务器皮肤库", "network": True},
        {"plugins": ["OpenInv"], "feature": "背包组件里离线玩家的背包和末影箱"},
        {"plugins": ["dynmap"], "feature": "地图组件里这台服务器的地图", "network": True},
        {"plugins": ["ajLeaderboards"], "feature": "排行榜组件里这台服务器的变量排行（在线时长等）", "network": True},
        {"plugins": ["Parkour"], "feature": "排行榜组件里这台服务器的跑酷排行（不用跑酷可以忽略）", "network": True},
        {"plugins": ["LuckPerms"], "feature": "账号信息里的权限组"},
        {"plugins": ["ViaVersion", "ProtocolSupport"], "feature": "服务器概况里的兼容客户端版本范围"},
        {"plugins": ["Geyser-Spigot", "floodgate"], "feature": "服务器概况里的基岩版信息"},
        {"plugins": ["XConomy"], "feature": "账号信息里的余额变量（不用 XConomy 可以忽略）"},
        {"plugins": ["Residence"], "feature": "账号信息里的领地变量、地图上的领地（不用 Residence 可以忽略）"},
    ],
}
FEATURES["auth"] = FEATURES["sub"] = [
    {"plugins": ["SkinsRestorer"], "feature": "切服时刷新皮肤（皮肤数据由代理管理，网页皮肤功能走代理）"},
    *[f for f in FEATURES["server"] if f["plugins"] != ["SkinsRestorer"]],
]


def missing_optional(role: str, installed: set[str], elsewhere: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Optional plugin groups this server lacks and what that costs; ``elsewhere``: plugin → other
    servers that have it (for the network-wide ones the website then still works)."""
    result = []
    for item in FEATURES.get(role, FEATURES["server"]):
        if any(name in installed for name in item["plugins"]):
            continue
        others = sorted({s for name in item["plugins"] for s in elsewhere.get(name, [])})
        result.append({"plugins": item["plugins"], "feature": item["feature"],
                       "elsewhere": others if item.get("network") else [],
                       "covered": bool(item.get("network") and others), "network": bool(item.get("network"))})
    return result
CATEGORY_NAMES = {"required": "网页必选", "optional": "网页可选", "unrelated": "与网页无关"}

# What a server is in the network (2.7.0): a standalone server, a BungeeCord proxy, a sub-server
# AuthMeBungee lists in authServers ("auth"), or another sub-server ("sub"). All servers share one
# AuthMe database (MariaDB / MySQL) and the proxy's SkinsRestorer storage.
ROLE_RULES: dict[str, dict[str, tuple[str, str]]] = {
    "proxy": {
        "AuthMeBungee": ("required", "代理上的 AuthMe：跨服保持登录状态；它的 authServers 决定网页登录找哪台子服校验密码"),
        "SkinsRestorer": ("required", "皮肤组件、服务器皮肤库（皮肤数据由代理统一管理）"),
        "LuckPerms": ("optional", "跨服聊天里的权限组前缀"),
        "AuthMe": ("unrelated", ""), "PlaceholderAPI": ("unrelated", ""),
    },
    "sub": {
        "AuthMe": ("optional", "不是认证子服（AuthMeBungee 的 authServers）时可以不装；网页登录用认证子服"),
        "SkinsRestorer": ("optional", "代理模式：皮肤由代理管理，子服装上后切服时刷新皮肤"),
    },
    "auth": {
        "SkinsRestorer": ("optional", "代理模式：皮肤由代理管理，子服装上后切服时刷新皮肤"),
    },
}
REQUIRED_BY_ROLE = {
    "server": ("AuthMe", "PlaceholderAPI"),
    "auth": ("AuthMe", "PlaceholderAPI"),
    "sub": ("PlaceholderAPI",),
    "proxy": ("AuthMeBungee", "SkinsRestorer"),
}


def classify(plugin: dict[str, Any], placeholder_plugins: set[str], role: str = "server") -> tuple[str, str]:
    """(category, what the website uses it for) on a server with this role."""
    name = str(plugin.get("name", ""))
    if name in ROLE_RULES.get(role, {}):
        return ROLE_RULES[role][name]
    if role == "proxy" and name != "MatrixChatBridge":
        return "unrelated", ""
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
