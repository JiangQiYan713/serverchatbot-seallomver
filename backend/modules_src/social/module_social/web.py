"""The website extension of module_social: widgets and /api/ext/social/….

Split by feature: profiles.py (个人主页, attachments), channels.py (公共频道,
团队频道, 私信, red packets, exports), teams.py (团队). This file has the
widget list, the request router, privacy rules, follows and blocks.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .channels import ChannelRoutes
from .dms import DmRoutes
from .exports import ExportRoutes
from .packets import PacketRoutes
from .profiles import ProfileRoutes
from .store import PRIVACY_CHOICES, PRIVACY_KEYS
from .teams import TeamRoutes

if TYPE_CHECKING:
    from .module import SocialModule

PLAYER = re.compile(r"[A-Za-z0-9_.\-]{2,32}")
_BRIDGE = "MatrixChatBridge"
_WEB = {"modules": ["MCwebsite", "social"]}
_GAME = {"modules": ["MCwebsite", "social"], "optional": ["MCserver", _BRIDGE]}
_COINS = {"modules": ["MCwebsite", "social"], "optional": ["jcoin", "MCserver", _BRIDGE]}

PRIVACY_NAMES = {"self": "仅自己（和 owner）", "friends": "仅好友（互相关注）", "following": "我关注的人（含好友）",
                 "everyone": "所有人"}
# a setting may name a level differently
PRIVACY_NAMES_FOR = {"follow": {"self": "不允许别人关注我", "following": "只有我关注的人（回关）"},
                     "dm": {"self": "仅自己和 owner（不接收私信）", "friends": "仅好友（互相关注）"}}
PRIVACY_ITEMS = {"profile_view": "个人主页（Markdown）谁可以看", "profile_reuse": "谁可以调用我的个人主页 Markdown",
                 "birthday": "谁可以看到我的生日", "follow": "谁可以关注我", "dm": "谁可以给我发私信"}


class SocialWeb(ProfileRoutes, ChannelRoutes, DmRoutes, PacketRoutes, ExportRoutes, TeamRoutes):
    name = "social"
    script = "social.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "social_profile", "extras": ["owner"], "title": "个人主页", "tier": "player", "w": 5, "h": 6, "min_w": 2, "min_h": 3,
         "description": "编辑自己的个人主页（Markdown + 变量）、性别、状态、生日、附件；查看别人的主页",
         "dependencies": {**_COINS, "optional": [*_COINS["optional"], "OpenInv"]}},
        {"id": "social_channel", "extras": ["op", "owner"], "title": "公共频道", "tier": "player", "w": 6, "h": 7, "min_w": 3, "min_h": 4,
         "description": "所有人的公共频道：与各服务器的游戏聊天互通、代币红包、协管", "dependencies": _COINS},
        {"id": "social_friends", "title": "关注与好友", "tier": "player", "w": 4, "h": 5, "min_w": 2, "min_h": 3,
         "description": "我关注的人、关注我的人、好友（互相关注）；回关、拒绝被关注、拉黑", "dependencies": _WEB},
        {"id": "social_dm", "extras": ["owner"], "title": "私信", "tier": "player", "w": 6, "h": 6, "min_w": 3, "min_h": 4,
         "description": "和好友的私信（未读、历史），与游戏内悄悄话互通", "dependencies": _GAME},
        {"id": "social_privacy", "title": "隐私设置", "tier": "player", "w": 4, "h": 4, "min_w": 2, "min_h": 2,
         "description": "个人主页、调用主页、关注、私信分别允许谁", "dependencies": _WEB},
        {"id": "social_blocks", "title": "黑名单", "tier": "player", "w": 3, "h": 3, "min_w": 2, "min_h": 2,
         "description": "我单向拉黑的人；点“原谅”取消", "dependencies": _WEB},
        {"id": "social_history", "title": "聊天记录导出", "tier": "player", "w": 4, "h": 3, "min_w": 2, "min_h": 2,
         "description": "把公共频道、团队频道、私信的消息导出为 HTML 或 TXT（网页只保留最近的消息）",
         "dependencies": _WEB},
        {"id": "social_team", "title": "团队-主页", "tier": "player", "w": 5, "h": 6, "min_w": 2, "min_h": 3,
         "description": "我的团队（公告、成员、退出）和所有团队的列表：查看头像、公告和成员，加入或申请加入",
         "dependencies": _COINS},
        {"id": "social_team_channel", "title": "团队-频道", "tier": "player", "w": 6, "h": 7, "min_w": 3, "min_h": 4,
         "description": "团队成员的频道：代币红包、队长 / 副队长协管（和公共频道一样的布局与功能）", "dependencies": _COINS},
        {"id": "social_team_board", "title": "团队-贡献榜", "tier": "player", "w": 4, "h": 5, "min_w": 2, "min_h": 3,
         "description": "向贡献库贡献代币、贡献榜", "dependencies": {"modules": ["MCwebsite", "social", "jcoin"]}},
        {"id": "social_team_members", "title": "团队-成员管理", "tier": "player", "w": 5, "h": 6, "min_w": 3, "min_h": 3,
         "description": "队长 / 副队长：设为副队长、移出、转让队长、加入申请审批、黑名单、成员变更记录（owner 可查看所有团队）",
         "dependencies": _COINS},
        # 1.9.0-beta.3: 团队-管理 split into 团队-设置 (same id: saved layouts keep it), 团队-公告, 团队-贡献库,
        # 团队-贡献库记录; module_MCwebsite 2.12.0-beta.4+ adds the new ones below it once (split_from)
        {"id": "social_team_admin", "title": "团队-设置", "tier": "player", "w": 5, "h": 5, "min_w": 2, "min_h": 3,
         "description": "队长 / 副队长：团队名称、头像、加入方式、加入审批和加入条件",
         "dependencies": {"modules": ["MCwebsite", "social"], "optional": ["MCserver", _BRIDGE, "PlaceholderAPI"]}},
        {"id": "social_team_notice", "title": "团队-公告", "tier": "player", "w": 5, "h": 5, "min_w": 3, "min_h": 3,
         "split_from": "social_team_admin",
         "description": "队长 / 副队长：编辑团队公告（Markdown，带工具栏和示例）",
         "dependencies": {"modules": ["MCwebsite", "social"]}},
        {"id": "social_team_pool", "title": "团队-贡献库", "tier": "player", "w": 4, "h": 4, "min_w": 2, "min_h": 3,
         "split_from": "social_team_admin",
         "description": "队长 / 副队长：贡献库余额、用贡献库升级团队、补助队员",
         "dependencies": {"modules": ["MCwebsite", "social", "jcoin"]}},
        {"id": "social_team_log", "title": "团队-贡献库记录", "tier": "player", "w": 5, "h": 4, "min_w": 3, "min_h": 2,
         "split_from": "social_team_admin",
         "description": "贡献、升级、补助的记录（owner 可以删除）",
         "dependencies": {"modules": ["MCwebsite", "social", "jcoin"]}},
    ]

    @property
    def version(self) -> str:
        """The module's version (shown in the example CSS header)."""
        return str(getattr(self.module.context, "version", "") or "")

    def __init__(self, module: SocialModule):
        self.module = module

    # ------------------------------------------------------------ helpers

    @property
    def store(self):
        store = self.module.store
        if store is None:
            raise self.error(503, "社交模块没有运行")
        return store

    @property
    def options(self):
        return self.module.options

    def error(self, status: int, message: str) -> Exception:
        website = self.module.website()
        return website.Error(status, message) if website is not None else RuntimeError(message)

    def audit(self, viewer: Any, action: str, target: str = "", detail: dict[str, Any] | None = None) -> None:
        website = self.module.website()
        if website is not None:
            website.audit(viewer, action, target=target, detail=detail)

    def player_name(self, raw: Any) -> str:
        name = str(raw or "").strip()
        if not PLAYER.fullmatch(name):
            raise self.error(400, "玩家名无效")
        return self.store.name_of(name) if self.store.known(name) else name

    @staticmethod
    def is_owner(viewer: Any) -> bool:
        return bool(getattr(viewer, "is_owner", False))

    def avatar(self, name: str) -> str:
        website = self.module.website()
        return website.avatar_url(name) if website is not None and hasattr(website, "avatar_url") else ""

    # ------------------------------------------------------------ privacy

    def relation_allows(self, owner: str, viewer: str, level: str) -> bool:
        """``level`` of ``owner``'s privacy setting, for ``viewer`` ("" = guest)."""
        if not viewer:
            return level == "everyone"
        if owner.casefold() == viewer.casefold():
            return True
        if self.store.blocked(owner, viewer):
            return False
        if level == "everyone":
            return True
        if level == "friends":
            return self.store.friends(owner, viewer)
        if level == "following":
            return self.store.follows(owner, viewer)
        return False   # self

    def allowed(self, owner: str, viewer: str, key: str) -> bool:
        return self.relation_allows(owner, viewer, self.store.privacy(owner)[key])

    def birthday_visible(self, owner: str, viewer: str, public: bool) -> bool:
        """module_MCwebsite asks this for the birthday widget and profiles; ``public`` is the
        birthday's own switch, used until the player chooses in 隐私设置."""
        if self.module.store is None:
            return public or owner.casefold() == viewer.casefold()
        level = self.store.privacy(owner)["birthday"] or ("everyone" if public else "self")
        return self.relation_allows(owner, viewer, level)

    # ------------------------------------------------------------ website hooks

    def visible(self, widget_id: str, role: str) -> bool:
        if widget_id in ("social_team_board", "social_team_pool", "social_team_log"):
            return self.module.jcoin() is not None
        return True

    def shares_inventory(self, owner: str, viewer: str, server_id: str) -> bool:
        """MCwebsite asks before showing ``owner``'s inventory to ``viewer``."""
        if self.module.store is None or not self.allowed(owner, viewer, "profile_view"):
            return False
        return server_id in self.inventory_servers(self.store.profile(owner)["markdown"])

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        if not viewer.guest:
            self.store.remember_name(viewer.name)
            self.store.touch(viewer.name, "web")
        if widget_id == "social_profile":
            return await self.profile_widget(viewer)
        if widget_id == "social_channel":
            return self.channel_widget(viewer)
        if widget_id == "social_friends":
            return self.relations(viewer)
        if widget_id == "social_dm":
            return self.dm_list(viewer)
        if widget_id == "social_privacy":
            return self.privacy_view(viewer)
        if widget_id == "social_blocks":
            return {"blocks": [{"name": b["name"], "since": int(b["created"] * 1000), "avatar": self.avatar(b["name"])}
                               for b in self.store.blocks(viewer.name)]}
        if widget_id == "social_history":
            return self.export_list(viewer)
        if widget_id == "social_team":
            return self.team_home(viewer)
        if widget_id == "social_team_channel":
            return self.team_channel_widget(viewer)
        if widget_id == "social_team_board":
            return self.team_board(viewer)
        if widget_id == "social_team_members":
            return self.team_members_widget(viewer)
        return self.team_admin(viewer)

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any],
                     query: dict[str, str]) -> Any:
        if viewer.guest:
            raise self.error(403, "游客不能使用社交功能，请用游戏账号登录")
        self.store.remember_name(viewer.name)
        self.store.touch(viewer.name, "web")
        parts = path.strip("/").split("/")
        head = parts[0]
        handler = {
            "profile": self.handle_profile, "attachments": self.handle_attachments, "file": self.handle_file,
            "privacy": self.handle_privacy, "follow": self.handle_follow, "follower": self.handle_follow,
            "block": self.handle_block, "relations": self.handle_relations, "players": self.handle_players,
            "channels": self.handle_channels, "channel": self.handle_channel, "message": self.handle_message,
            "redpacket": self.handle_redpacket, "dm": self.handle_dm, "dms": self.handle_dm,
            "bridge": self.handle_bridge, "groups": self.handle_groups, "moderator": self.handle_moderator, "export": self.handle_export,
            "teams": self.handle_teams, "team": self.handle_team,
        }.get(head)
        if handler is None:
            raise self.error(404, "没有这个功能")
        return await handler(method, parts, viewer, data, query)

    # ------------------------------------------------------------ privacy settings

    def privacy_view(self, viewer: Any) -> dict[str, Any]:
        values = self.store.privacy(viewer.name)
        if not values["birthday"]:
            website = self.module.website()
            public = getattr(website, "birthday_public", None)
            values["birthday"] = "everyone" if callable(public) and public(viewer.name) else "self"
        return {"values": values, "items": PRIVACY_ITEMS,
                "choices": {key: [{"id": level, "name": PRIVACY_NAMES_FOR.get(key, {}).get(level, PRIVACY_NAMES[level])}
                                  for level in PRIVACY_CHOICES[key]] for key in PRIVACY_KEYS}}

    async def handle_privacy(self, method, parts, viewer, data, query):
        if method == "GET":
            return self.privacy_view(viewer)
        if method != "PUT":
            raise self.error(405, "不支持")
        values = {}
        for key in PRIVACY_KEYS:
            if key in data:
                if data[key] not in PRIVACY_CHOICES[key]:
                    raise self.error(400, "隐私选项无效")
                values[key] = data[key]
        self.store.save_privacy(viewer.name, values)
        return {"ok": True, **self.privacy_view(viewer)}

    # ------------------------------------------------------------ follows and blocks

    def relations(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        following = store.following(viewer.name)
        followers = store.followers(viewer.name)
        mine = {f["key"] for f in following}
        theirs = {f["key"] for f in followers}

        def row(item):
            return {"name": item["name"], "since": int(item["created"] * 1000), "avatar": self.avatar(item["name"]),
                    "friend": item["key"] in mine and item["key"] in theirs}

        return {"name": viewer.name, "following": [row(f) for f in following], "followers": [row(f) for f in followers],
                "friends": [row(f) for f in following if f["key"] in theirs],
                "followPrivacy": PRIVACY_NAMES[store.privacy(viewer.name)["follow"]]}

    async def handle_relations(self, method, parts, viewer, data, query):
        return self.relations(viewer)

    async def handle_players(self, method, parts, viewer, data, query):
        """GET players?q=: names the site knows (for the follow / profile search)."""
        query_text = str(query.get("q", "")).strip()[:32]
        names = self.store.search_names(query_text) if len(query_text) >= 1 else []
        return {"players": [{"name": n, "avatar": self.avatar(n)} for n in names]}

    async def handle_follow(self, method, parts, viewer, data, query):
        store = self.store
        if parts[0] == "follower":       # DELETE follower/<name>: 拒绝被关注 (remove a follower)
            if method != "DELETE" or len(parts) != 2:
                raise self.error(405, "不支持")
            other = self.player_name(parts[1])
            store.unfollow(other, viewer.name)
            return {"ok": True, **self.relations(viewer)}
        if method == "POST":
            other = self.player_name(data.get("name"))
            if other.casefold() == viewer.name.casefold():
                raise self.error(400, "不能关注自己")
            if store.blocked(viewer.name, other):
                raise self.error(409, f"你拉黑了 {other}，先在黑名单里原谅 TA")
            if not self.allowed(other, viewer.name, "follow"):
                raise self.error(403, f"{other} 不允许你关注（TA 的隐私设置）")
            store.remember_name(other)
            store.follow(viewer.name, other)
            return {"ok": True, "friend": store.friends(viewer.name, other), **self.relations(viewer)}
        if method == "DELETE" and len(parts) == 2:
            store.unfollow(viewer.name, self.player_name(parts[1]))
            return {"ok": True, **self.relations(viewer)}
        raise self.error(405, "不支持")

    async def handle_block(self, method, parts, viewer, data, query):
        store = self.store
        if method == "POST":
            other = self.player_name(data.get("name"))
            if other.casefold() == viewer.name.casefold():
                raise self.error(400, "不能拉黑自己")
            store.remember_name(other)
            store.block(viewer.name, other)
        elif method == "DELETE" and len(parts) == 2:     # 原谅
            store.unblock(viewer.name, self.player_name(parts[1]))
        else:
            raise self.error(405, "不支持")
        return {"ok": True, "blocks": [{"name": b["name"], "since": int(b["created"] * 1000),
                                        "avatar": self.avatar(b["name"])} for b in store.blocks(viewer.name)]}
