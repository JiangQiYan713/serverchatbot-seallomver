"""Channels: the public channel (id 1), team channels and private messages
between friends; red packets; exports.

Power in a channel (who may do what):

* public: owner (elevated) 100, moderators 50, everyone else 20, guests and
  banned players 0 (they see nothing sent after the ban and cannot send);
* team: owner 100, leader 90, vice leaders 50, members 20;
* private messages: both friends 100.

Moderating someone (mute, ban, hiding a message) needs at least 50 and more
than they have. A hidden message is seen only by its sender and by those with
50 or more. Editing / deleting / hiding leaves a history line.
"""
from __future__ import annotations

import json
import time
from typing import Any

from . import rich
from .redpackets import split
from .store import PUBLIC_CHANNEL

FOREVER = 1e18
MAX_PAGE = 100


class ChannelRoutes:
    """Channel routes (mixed into SocialWeb)."""

    # ------------------------------------------------------------ rules

    def social_admin(self, viewer: Any) -> bool:
        """Elevated owners (and OPs when management.social is op)."""
        can = getattr(viewer, "can", None)
        return self.is_owner(viewer) or (callable(can) and bool(can("social")))

    def power(self, channel: dict[str, Any], viewer: Any) -> int:
        if viewer.guest:
            return 0
        if self.social_admin(viewer) and channel["kind"] != "dm":
            return 100
        store = self.store
        if channel["kind"] == "public":
            member = store.member(channel["id"], viewer.name)
            if member and member["banned_at"]:
                return 0
            return 50 if member and member["moderator"] else 20
        if channel["kind"] == "team":
            membership = store.team_of(viewer.name)
            if membership is None or membership["team_id"] != channel["team_id"]:
                return 0
            return {"leader": 90, "vice": 50}.get(membership["role"], 20)
        key = viewer.name.casefold()
        return 100 if key in (channel["a"], channel["b"]) else 0

    def power_of(self, channel: dict[str, Any], name: str) -> int:
        """Another player's power, for moderation. Owner IDs count as 100 (whether they are
        elevated right now is not known here), so moderators never mute or ban an owner."""
        store = self.store
        website = self.module.website()
        if channel["kind"] != "dm" and website is not None and name.casefold() in website.owners():
            return 100
        if channel["kind"] == "public":
            member = store.member(channel["id"], name)
            if member and member["banned_at"]:
                return 0
            return 50 if member and member["moderator"] else 20
        if channel["kind"] == "team":
            membership = store.team_of(name)
            if membership is None or membership["team_id"] != channel["team_id"]:
                return 0
            return {"leader": 90, "vice": 50}.get(membership["role"], 20)
        return 100

    def read_window(self, channel: dict[str, Any], viewer: Any) -> tuple[bool, float, float]:
        """(may read, from time, until time) — 0 = no limit."""
        if viewer.guest:
            return False, 0, 0
        if self.social_admin(viewer) and channel["kind"] != "dm":
            return True, 0, 0      # owners read channels without joining (4-7)
        store = self.store
        if channel["kind"] == "public":
            member = store.member(channel["id"], viewer.name)
            if member is None or member["left_at"]:
                return False, 0, 0
            return True, 0, member["banned_at"] or 0
        if channel["kind"] == "team":
            return self.power(channel, viewer) > 0, 0, 0
        return viewer.name.casefold() in (channel["a"], channel["b"]), 0, 0

    def can_send(self, channel: dict[str, Any], viewer: Any) -> tuple[bool, str]:
        store = self.store
        allowed, _from, until = self.read_window(channel, viewer)
        power = self.power(channel, viewer)
        if channel["kind"] == "dm":
            other = channel["b"] if channel["a"] == viewer.name.casefold() else channel["a"]
            if channel["a"] == channel["b"]:          # the conversation with oneself
                return True, ""
            if self.is_owner(viewer):                 # 仅自己和 owner: owners may always write (unless blocked)
                if store.blocked(other, viewer.name):
                    return False, f"{store.name_of(other)} 拉黑了你"
                return True, ""
            if not store.friends(viewer.name, other):
                return False, "你们已经不是好友（需要互相关注），不能再发私信"
            if not self.allowed(other, viewer.name, "dm"):
                return False, f"{store.name_of(other)} 的隐私设置不允许你发私信"
            return True, ""
        if not allowed or power <= 0 or until:
            return False, "你已被拉黑，不能在这个频道发言" if until else "请先加入频道"
        if channel["kind"] == "public":
            member = store.member(channel["id"], viewer.name)
            if member is None or member["left_at"]:
                if power < 100:
                    return False, "请先加入频道"
            elif member["muted_until"] > time.time() and power < 100:
                left = member["muted_until"] - time.time()
                return False, "你被禁言了" + ("（永久）" if member["muted_until"] >= FOREVER else f"，还剩 {int(left // 60) + 1} 分钟")
        elif channel["kind"] == "team":
            member = store.member(channel["id"], viewer.name)
            if member is not None and member["muted_until"] > time.time() and power < 50:
                return False, "你在团队频道被禁言了"
        return True, ""

    def channel_or_404(self, channel_id: Any) -> dict[str, Any]:
        try:
            channel = self.store.channel(int(channel_id))
        except (TypeError, ValueError):
            channel = None
        if channel is None:
            raise self.error(404, "没有这个频道")
        return channel

    def channel_title(self, channel: dict[str, Any], viewer_name: str) -> str:
        if channel["kind"] == "public":
            return "公共频道"
        if channel["kind"] == "team":
            team = self.store.team(channel["team_id"]) if channel["team_id"] else None
            return f"团队频道 · {team['name']}" if team else "团队频道（已解散）"
        other = channel["b"] if channel["a"] == viewer_name.casefold() else channel["a"]
        if channel["a"] == channel["b"]:
            return "我的备忘（发给自己）"
        return f"与 {self.store.name_of(other)} 的私信"

    # ------------------------------------------------------------ message views

    def message_view(self, message: dict[str, Any], viewer: Any, power: int, blocked: set[str],
                     channel: dict[str, Any], powers: dict[str, int] | None = None) -> dict[str, Any] | None:
        """``powers``: a cache of the senders' powers in this channel (one page of messages)."""
        mine = message["sender"] == viewer.name.casefold()
        if message["sender"] in blocked and not mine:
            return None
        if message["hidden"] and not mine and power < 50:
            return None
        extra = json.loads(message["extra"] or "{}")
        view: dict[str, Any] = {
            "id": message["id"], "sender": message["sender_name"], "mine": mine, "kind": message["kind"],
            "avatar": self.avatar(message["sender_name"]) if message["kind"] != "system" else "",
            "html": "" if message["deleted"] else message["html"], "created": int(message["created"] * 1000),
            "edited": bool(message["edited"]), "deleted": bool(message["deleted"]), "hidden": bool(message["hidden"]),
            "server": message["server"], "serverName": self.module.server_name(message["server"]) if message["server"] else "",
            "canEdit": mine and not message["deleted"] and message["kind"] == "text",
            "canDelete": mine and not message["deleted"] and message["kind"] in ("text", "redpacket"),
            "canHide": not mine and power >= 50 and message["kind"] in ("text", "game", "redpacket")
            and power > self._sender_power(channel, message["sender"], powers),
            "hasHistory": bool(message["edited"] or message["deleted"] or message["hidden"]),
        }
        if message["kind"] == "redpacket" and extra.get("packet"):
            view["packet"] = self.packet_summary(int(extra["packet"]), viewer.name)
        return view

    def _sender_power(self, channel: dict[str, Any], sender: str, powers: dict[str, int] | None) -> int:
        if powers is None:
            return self.power_of(channel, sender)
        if sender not in powers:
            powers[sender] = self.power_of(channel, sender)
        return powers[sender]

    def channel_state(self, channel: dict[str, Any], viewer: Any) -> dict[str, Any]:
        store = self.store
        member = store.member(channel["id"], viewer.name)
        allowed, _from, until = self.read_window(channel, viewer)
        can_send, why = self.can_send(channel, viewer)
        power = self.power(channel, viewer)
        state = {
            "id": channel["id"], "kind": channel["kind"], "title": self.channel_title(channel, viewer.name),
            "canRead": allowed, "canSend": can_send, "why": why, "power": power,
            "joined": bool(member and not member["left_at"]), "banned": bool(member and member["banned_at"]),
            "muted": bool(member and member["muted_until"] > time.time()),
            "canModerate": power >= 50, "isAdmin": self.social_admin(viewer) and channel["kind"] != "dm",
            "redPackets": self.module.jcoin() is not None,
            "coin": self.module.jcoin().coin_name if self.module.jcoin() is not None else "",
            "taxPercent": self.module.jcoin().tax_percent if self.module.jcoin() is not None else 0,
            "keepDays": self.options.keep_days,
            "maxChars": self.options.max_chars, "maxPackets": self.options.packet_max_count,
            "sigmaPercent": self.options.packet_sigma_percent, "refundHours": self.options.packet_refund_hours,
            "readOnlyUntil": int(until * 1000) if until else 0,
        }
        if channel["kind"] == "public":
            state["members"] = sum(1 for m in store.members(channel["id"]) if not m["left_at"] and not m["banned_at"])
        return state

    def channel_widget(self, viewer: Any) -> dict[str, Any]:
        channel = self.store.channel(PUBLIC_CHANNEL)
        return {"channel": self.channel_state(channel, viewer), "me": viewer.name}

    # ------------------------------------------------------------ /channels, /channel/<id>/…

    async def handle_channels(self, method, parts, viewer, data, query):
        """Channels the viewer can read (owners: every team channel too)."""
        store = self.store
        result = [self.channel_state(store.channel(PUBLIC_CHANNEL), viewer)]
        membership = store.team_of(viewer.name)
        for team in store.teams():
            if self.social_admin(viewer) or (membership and membership["team_id"] == team["id"]):
                full = store.team(team["id"])
                result.append(self.channel_state(store.channel(full["channel_id"]), viewer))
        return {"channels": result}

    async def handle_channel(self, method, parts, viewer, data, query):
        if len(parts) < 2:
            raise self.error(404, "没有这个频道")
        channel = self.channel_or_404(parts[1])
        action = parts[2] if len(parts) > 2 else ""
        store = self.store
        if method == "GET" and action == "":
            if query.get("around"):
                return self.messages_around(channel, viewer, query)
            return self.read_messages(channel, viewer, query)
        if method == "GET" and action == "search":
            return self.search(channel, viewer, query)
        if method == "POST" and action == "join":
            if channel["kind"] != "public":
                raise self.error(400, "只有公共频道需要加入")
            member = store.member(channel["id"], viewer.name)
            if member and member["banned_at"]:
                raise self.error(403, "你已被拉黑，不能加入")
            store.join(channel["id"], viewer.name)
            return {"ok": True, "channel": self.channel_state(channel, viewer)}
        if method == "POST" and action == "leave":
            if channel["kind"] != "public":
                raise self.error(400, "团队频道请在团队里退出")
            store.leave(channel["id"], viewer.name)
            return {"ok": True, "channel": self.channel_state(channel, viewer)}
        if method == "POST" and action == "read":
            if self.read_window(channel, viewer)[0]:
                store.set_member(channel["id"], viewer.name, last_read=int(data.get("id") or 0))
            return {"ok": True}
        if method == "POST" and action == "messages":
            return await self.send_message(channel, viewer, data)
        if method == "POST" and action == "redpacket":
            return await self.send_red_packet(channel, viewer, data)
        if method == "POST" and action in ("mute", "ban"):
            return self.moderate(channel, viewer, action, data)
        if method == "GET" and action == "members":
            if self.power(channel, viewer) < 50:
                raise self.error(403, "只有协管以上可以查看成员管理")
            now = time.time()
            return {"members": [{"name": m["name"], "moderator": bool(m["moderator"]),
                                 "muted": m["muted_until"] > now, "mutedForever": m["muted_until"] >= FOREVER,
                                 "mutedUntil": int(m["muted_until"] * 1000) if m["muted_until"] < FOREVER else 0,
                                 "banned": bool(m["banned_at"]), "joined": not m["left_at"]}
                                for m in store.members(channel["id"])]}
        raise self.error(405, "不支持")

    def read_messages(self, channel: dict[str, Any], viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        store = self.store
        allowed, from_time, until = self.read_window(channel, viewer)
        if not allowed:
            raise self.error(403, "加入频道后才能看到消息")

        def number(key: str) -> float:
            try:
                return float(query.get(key) or 0)
            except ValueError:
                return 0.0

        now = time.time()
        after, before, since = int(number("after")), int(number("before")), number("since") / 1000
        rows = store.messages(channel["id"], after=after, before=before, since=since, limit=MAX_PAGE,
                              until=until, from_time=from_time)
        power = self.power(channel, viewer)
        blocked = store.blocked_keys(viewer.name)
        powers: dict[str, int] = {}
        views, gone = [], []
        for message in rows:
            view = self.message_view(message, viewer, power, blocked, channel, powers)
            if view is not None:
                views.append(view)
            elif since:   # changed since the last poll and hidden from this viewer now: the browser removes it
                gone.append(message["id"])
        return {"messages": views, "removed": gone, "now": int(now * 1000), "more": len(rows) == MAX_PAGE and not since,
                "channel": self.channel_state(channel, viewer)}

    def _views(self, channel: dict[str, Any], viewer: Any, rows: list[dict[str, Any]], *, blocked: bool = True) -> list[dict]:
        power = self.power(channel, viewer)
        hidden_senders = self.store.blocked_keys(viewer.name) if blocked else set()
        powers: dict[str, int] = {}
        views = (self.message_view(m, viewer, power, hidden_senders, channel, powers) for m in rows)
        return [v for v in views if v is not None]

    def messages_around(self, channel: dict[str, Any], viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        """?around=<id>: 50 messages before it, it and 50 after (定位到原文)."""
        store = self.store
        allowed, from_time, until = self.read_window(channel, viewer)
        if not allowed:
            raise self.error(403, "加入频道后才能看到消息")
        try:
            target = int(query["around"])
        except ValueError as error:
            raise self.error(400, "消息编号无效") from error
        before = store.messages(channel["id"], before=target + 1, limit=51, until=until, from_time=from_time)
        after = store.messages(channel["id"], after=target, limit=50, until=until, from_time=from_time)
        rows = before + after
        first = rows[0]["id"] if rows else target
        last = rows[-1]["id"] if rows else target
        return {"messages": self._views(channel, viewer, rows), "now": int(time.time() * 1000),
                "older": store.has_messages(channel["id"], below=first),
                "newer": store.has_messages(channel["id"], above=last, until=until),
                "channel": self.channel_state(channel, viewer)}

    def search(self, channel: dict[str, Any], viewer: Any, query: dict[str, str]) -> dict[str, Any]:
        """?sender= &q= (keyword / emoji) &kind=redpacket|game &from= &to= (ms): newest first, at most 200.
        Hidden messages only for their sender and moderators; deleted ones without their text."""
        store = self.store
        allowed, _from, until = self.read_window(channel, viewer)
        if not allowed:
            raise self.error(403, "加入频道后才能查找消息")
        sender = str(query.get("sender", "")).strip()
        if sender:
            sender = self.player_name(sender)
        kind = query.get("kind", "")
        if kind not in ("", "redpacket", "game", "text"):
            raise self.error(400, "类型无效")

        def stamp(key: str) -> float:
            try:
                return max(0.0, float(query.get(key) or 0) / 1000)
            except ValueError:
                return 0.0

        text = str(query.get("q", "")).strip()[:100]
        if not (sender or text or kind or stamp("from") or stamp("to")):
            raise self.error(400, "请至少填写一个条件")
        rows = store.search_messages(channel["id"], sender=sender, text=text, kind=kind, start=stamp("from"),
                                     end=stamp("to"), until=until, limit=201)
        views = self._views(channel, viewer, rows[:200], blocked=False)
        return {"messages": views, "more": len(rows) > 200}

    async def send_message(self, channel: dict[str, Any], viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        store = self.store
        ok, why = self.can_send(channel, viewer)
        if not ok:
            raise self.error(403, why)
        try:
            html, plain = rich.clean(data.get("html", data.get("text")), self.options.max_chars,
                                     is_html="html" in data)
        except rich.TextError as error:
            raise self.error(400, str(error)) from error
        if channel["kind"] == "public" and store.member(channel["id"], viewer.name) is None:
            store.join(channel["id"], viewer.name)
        message_id = store.add_message(channel["id"], viewer.name, "text", html, plain)
        store.set_member(channel["id"], viewer.name, last_read=message_id)
        if channel["kind"] == "public":
            self.module.context.spawn(self.module.say_in_game(viewer.name, html))
        elif channel["kind"] == "dm" and channel["a"] != channel["b"]:
            other = channel["b"] if channel["a"] == viewer.name.casefold() else channel["a"]
            self.module.context.spawn(self.module.tell_in_game(viewer.name, store.name_of(other), html))
        return {"ok": True, "id": message_id}

    def moderate(self, channel: dict[str, Any], viewer: Any, action: str, data: dict[str, Any]) -> dict[str, Any]:
        store = self.store
        if channel["kind"] == "dm":
            raise self.error(400, "私信里不能禁言或拉黑（可以在好友里拉黑对方）")
        target = self.player_name(data.get("name"))
        power = self.power(channel, viewer)
        if power < 50 or power <= self.power_of(channel, target) or target.casefold() == viewer.name.casefold():
            raise self.error(403, "只能管理权限比你低的人（协管 50、owner 100）")
        if action == "mute":
            seconds = data.get("seconds")
            if seconds is None:
                until = 0.0
            elif isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0:
                raise self.error(400, "禁言时长无效（秒，0 = 永久）")
            else:
                until = FOREVER if seconds == 0 else time.time() + float(seconds)
            store.set_member(channel["id"], target, muted_until=until)
            self.audit(viewer, "social.mute", target, {"channel": channel["id"], "seconds": seconds})
        else:
            if channel["kind"] != "public":
                raise self.error(400, "团队成员请在团队里移出")
            banned = bool(data.get("banned", True))
            store.set_member(channel["id"], target, banned_at=time.time() if banned else 0)
            self.audit(viewer, "social.ban", target, {"channel": channel["id"], "banned": banned})
        return {"ok": True}

    # ------------------------------------------------------------ /message/<id>

    async def handle_message(self, method, parts, viewer, data, query):
        store = self.store
        if len(parts) < 2 or not parts[1].isdigit():
            raise self.error(404, "没有这条消息")
        message = store.message(int(parts[1]))
        if message is None:
            raise self.error(404, "没有这条消息")
        channel = store.channel(message["channel_id"])
        allowed, _from, until = self.read_window(channel, viewer)
        if not allowed or (until and message["created"] > until):
            raise self.error(404, "没有这条消息")
        mine = message["sender"] == viewer.name.casefold()
        power = self.power(channel, viewer)
        action = parts[2] if len(parts) > 2 else ""
        if method == "PUT" and not action:
            if not mine or message["deleted"] or message["kind"] != "text":
                raise self.error(403, "只能编辑自己的文字消息")
            try:
                html, plain = rich.clean(data.get("html"), self.options.max_chars)
            except rich.TextError as error:
                raise self.error(400, str(error)) from error
            store.update_message(message["id"], viewer.name, "edit", html=html, plain=plain, edited=1)
            return {"ok": True}
        if method == "DELETE" and not action:
            if not mine:
                raise self.error(403, "只能删除自己的消息；协管可以把别人的消息设为仅协管和发送者可见")
            store.update_message(message["id"], viewer.name, "delete", deleted=1)
            return {"ok": True}
        if method == "POST" and action == "hide":
            if mine or power < 50 or power <= self.power_of(channel, message["sender"]):
                raise self.error(403, "只有权限比发送者高的协管可以隐藏")
            hidden = bool(data.get("hidden", True))
            store.update_message(message["id"], viewer.name, "hide" if hidden else "unhide", hidden=int(hidden))
            self.audit(viewer, "social.hide", message["sender"], {"message": message["id"], "hidden": hidden})
            return {"ok": True}
        if method == "GET" and action == "history":
            if not mine and power < 50:
                raise self.error(403, "只有发送者和协管可以查看修改记录")
            return {"history": [{"at": int(h["at"] * 1000), "actor": h["actor"], "action": h["action"],
                                 "html": h["html"]} for h in store.history(message["id"])],
                    "current": "" if message["deleted"] else message["html"]}
        raise self.error(405, "不支持")

    # ------------------------------------------------------------ moderators and the bridge (public channel)

    async def handle_moderator(self, method, parts, viewer, data, query):
        if method != "PUT":
            raise self.error(405, "不支持")
        if not self.social_admin(viewer):
            raise self.error(403, "只有 owner 可以设置协管")
        target = self.player_name(data.get("name"))
        moderator = bool(data.get("moderator", True))
        self.store.set_member(PUBLIC_CHANNEL, target, moderator=int(moderator))
        self.audit(viewer, "social.moderator", target, {"moderator": moderator})
        return {"ok": True}

    async def handle_bridge(self, method, parts, viewer, data, query):
        channel = self.store.channel(PUBLIC_CHANNEL)
        if self.power(channel, viewer) < 50:
            raise self.error(403, "只有协管和 owner 可以设置服务器互通")
        if method == "PUT":
            settings = data.get("servers")
            if not isinstance(settings, dict):
                raise self.error(400, "格式错误")
            for server_id, values in list(settings.items())[:100]:
                if isinstance(values, dict):
                    self.store.set_bridge(str(server_id)[:64], bool(values.get("toGame", True)),
                                          bool(values.get("fromGame", True)))
            self.audit(viewer, "social.bridge", detail={"servers": settings})
        bridge = self.module.bridge_settings()
        connected = {s["serverId"] for s in self.module.social_servers()}
        return {"servers": [{"id": sid, "name": self.module.server_name(sid), "connected": sid in connected, **values}
                            for sid, values in sorted(bridge.items())]}

    # ------------------------------------------------------------ private messages

    def dm_list(self, viewer: Any) -> dict[str, Any]:
        """Friends and every conversation, plus the one with oneself; pinned ones first, each
        group by the newest message."""
        store = self.store
        me = viewer.name.casefold()
        friends = set(store.friend_keys(viewer.name))
        pins = store.dm_pins(viewer.name)
        rows = {}
        for channel in store.dm_channels(viewer.name):
            other = channel["b"] if channel["a"] == me else channel["a"]
            rows[other] = channel
        result = []
        for key in friends | set(rows) | {me}:
            channel = rows.get(key)
            member = store.member(channel["id"], viewer.name) if channel else None
            last = store.last_message(channel["id"]) if channel else None
            mine = key == me
            result.append({
                "name": viewer.name if mine else store.name_of(key), "avatar": self.avatar(viewer.name if mine else store.name_of(key)),
                "friend": key in friends, "self": mine, "pinned": key in pins,
                "channel": channel["id"] if channel else None,
                "unread": store.unread(channel["id"], viewer.name, member["last_read"] if member else 0) if channel and not mine else 0,
                "last": {"text": "（已删除）" if last["deleted"] else last["plain"][:60],
                         "at": int(last["created"] * 1000)} if last else None,
            })
        result.sort(key=lambda r: (not r["pinned"], -(r["last"]["at"] if r["last"] else 0), not r["self"], r["name"].casefold()))
        return {"me": viewer.name, "conversations": result}

    async def handle_dm(self, method, parts, viewer, data, query):
        store = self.store
        if parts[0] == "dms" or (method == "GET" and len(parts) == 1):
            return self.dm_list(viewer)
        if len(parts) == 3 and parts[2] == "pin" and method == "PUT":
            other = self.player_name(parts[1])
            store.pin_dm(viewer.name, other, bool(data.get("pinned")))
            return {"ok": True, **self.dm_list(viewer)}
        if len(parts) == 2 and method == "POST":
            other = self.player_name(parts[1])
            existing = store.dm_channel(viewer.name, other, create=False)
            if existing is None:
                if other.casefold() != viewer.name.casefold() and not store.friends(viewer.name, other) \
                        and not (self.is_owner(viewer) and not store.blocked(other, viewer.name)):
                    raise self.error(403, "只有好友（互相关注）之间可以发私信")
                existing = store.dm_channel(viewer.name, other)
            return {"channel": self.channel_state(existing, viewer)}
        raise self.error(405, "不支持")

    # ------------------------------------------------------------ red packets

    def packet_summary(self, packet_id: int, name: str) -> dict[str, Any] | None:
        packet = self.store.red_packet(packet_id)
        if packet is None:
            return None
        claimed = packet["claims"]
        mine = next((c for c in claimed if c["key"] == name.casefold()), None)
        return {"id": packet["id"], "total": packet["total"], "count": packet["count"], "claimed": len(claimed),
                "mode": packet["mode"], "mine": mine["amount"] if mine else None,
                "done": len(claimed) >= packet["count"] or bool(packet["refunded"]),
                "refunded": bool(packet["refunded"]), "sender": packet["sender"]}

    async def send_red_packet(self, channel: dict[str, Any], viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        jcoin = self.module.jcoin()
        if jcoin is None:
            raise self.error(404, "没有安装代币模块（module_jcoin），不能发红包")
        ok, why = self.can_send(channel, viewer)
        if not ok:
            raise self.error(403, why)
        count, total = data.get("count"), data.get("total")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (count, total)):
            raise self.error(400, "红包个数和总金额必须是整数")
        if not 1 <= count <= self.options.packet_max_count:
            raise self.error(400, f"红包个数是 1–{self.options.packet_max_count}")
        tax = jcoin.tax_for(total)          # like a transfer: the tax comes out of what is sent (rounded down)
        sent = total - tax
        if sent < count:
            raise self.error(400, f"每个红包至少 1：扣税 {tax} 后发出 {sent}，不能少于个数" if tax else "每个红包至少 1：总金额不能少于个数")
        mode = data.get("mode", "random")
        sigma_raw = data.get("sigma")
        mean = sent / count
        sigma = mean * self.options.packet_sigma_percent / 100 if sigma_raw in (None, "") else sigma_raw
        if isinstance(sigma, bool) or not isinstance(sigma, (int, float)) or sigma < 0:
            raise self.error(400, "标准差必须是不小于 0 的数")
        try:
            amounts = split(sent, count, str(mode), float(sigma))
        except ValueError as error:
            raise self.error(400, str(error)) from error
        try:
            text, _plain = rich.clean(str(data.get("text") or "恭喜发财，大吉大利"), 60, is_html=False)
        except rich.TextError as error:
            raise self.error(400, str(error)) from error
        try:
            jcoin.spend(viewer.name, total, "redpacket_send", note=self.channel_title(channel, viewer.name)
                        + (f" · 税 {tax}" if tax else ""))
        except jcoin.BalanceError as error:
            raise self.error(409, str(error)) from error
        store = self.store
        packet_id = store.add_red_packet(viewer.name.casefold(), sent, amounts, str(mode), float(sigma))
        message_id = store.add_message(channel["id"], viewer.name, "redpacket", text, _plain,
                                       extra={"packet": packet_id})
        store.set_packet_message(packet_id, message_id)
        if channel["kind"] == "public" and store.member(channel["id"], viewer.name) is None:
            store.join(channel["id"], viewer.name)
        return {"ok": True, "id": message_id, "packet": packet_id, "tax": tax, "sent": sent}

    async def handle_redpacket(self, method, parts, viewer, data, query):
        store = self.store
        if len(parts) < 2 or not parts[1].isdigit():
            raise self.error(404, "没有这个红包")
        packet = store.red_packet(int(parts[1]))
        if packet is None:
            raise self.error(404, "没有这个红包")
        message = store.message(packet["message_id"])
        channel = store.channel(message["channel_id"]) if message else None
        allowed = channel is not None and self.read_window(channel, viewer)[0]
        if not allowed:
            raise self.error(404, "没有这个红包")
        if method == "POST" and len(parts) == 3 and parts[2] == "claim":
            if message["deleted"]:
                raise self.error(409, "这个红包已被撤回")
            if channel["kind"] == "dm" and channel["a"] == channel["b"]:
                raise self.error(409, "发给自己的红包没有人会领取，到期后自动退还")
            jcoin = self.module.jcoin()
            if jcoin is None:
                raise self.error(503, "代币模块没有运行")
            amount = store.claim_packet(packet["id"], viewer.name)
            if amount is None:
                summary = self.packet_summary(packet["id"], viewer.name)
                raise self.error(409, "你已经领过了" if summary["mine"] is not None else
                                 "红包已经退还" if summary["refunded"] else "红包已经被领完了")
            try:
                jcoin.grant(viewer.name, amount, "redpacket_claim", other=store.name_of(packet["sender"]))
            except jcoin.BalanceError as error:
                store.unclaim_packet(packet["id"], viewer.name)
                raise self.error(409, str(error)) from error
            store.update_message(message["id"], viewer.name, "claim")
            return {"ok": True, "amount": amount, "packet": self.packet_detail(packet["id"], viewer.name)}
        if method == "GET":
            return {"packet": self.packet_detail(packet["id"], viewer.name)}
        raise self.error(405, "不支持")

    def packet_detail(self, packet_id: int, name: str) -> dict[str, Any]:
        packet = self.store.red_packet(packet_id)
        summary = self.packet_summary(packet_id, name)
        claims = [{"name": c["name"], "amount": c["amount"], "at": int(c["at"] * 1000)} for c in packet["claims"]]
        best = max(claims, key=lambda c: c["amount"])["name"] if summary["done"] and claims and packet["mode"] == "random" else ""
        left = packet["total"] - sum(c["amount"] for c in claims)
        return {**summary, "claims": claims, "best": best, "left": left, "senderName": self.store.name_of(packet["sender"]),
                "created": int(packet["created"] * 1000),
                "expires": int((packet["created"] + self.options.packet_refund_hours * 3600) * 1000),
                "coin": self.module.jcoin().coin_name if self.module.jcoin() is not None else ""}

    async def refund_packets(self) -> None:
        """Unclaimed coins go back to the sender after refund_hours."""
        jcoin = self.module.jcoin()
        store = self.module.store
        if jcoin is None or store is None:
            return
        for packet in store.expired_packets(time.time() - self.options.packet_refund_hours * 3600):
            left = packet["total"] - sum(c["amount"] for c in packet["claims"])
            if not store.mark_refunded(packet["id"]):
                continue
            if left > 0:
                try:
                    jcoin.grant(store.name_of(packet["sender"]), left, "redpacket_refund",
                                note=f"红包 #{packet['id']} 未领完")
                except Exception:   # noqa: BLE001 - logged; the packet is marked refunded
                    self.module.context.logger.exception("红包 #%s 退还失败", packet["id"])
            if packet["message_id"]:
                store.update_message(packet["message_id"], "系统", "refund")

    # ------------------------------------------------------------ exports

    def export_list(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        result = []
        seen = set()
        for channel in store.member_channels(viewer.name):
            if channel["id"] in seen:
                continue
            seen.add(channel["id"])
            result.append({"id": channel["id"], "title": self.channel_title(channel, viewer.name),
                           "kind": channel["kind"], "left": bool(channel["left_at"]), "banned": bool(channel["banned_at"])})
        for channel in store.dm_channels(viewer.name):
            result.append({"id": channel["id"], "title": self.channel_title(channel, viewer.name), "kind": "dm",
                           "left": False, "banned": False})
        if not any(c["id"] == PUBLIC_CHANNEL for c in result):
            result.insert(0, {"id": PUBLIC_CHANNEL, "title": "公共频道", "kind": "public", "left": True, "banned": False,
                              "never": True})
        return {"channels": result, "keepDays": self.options.keep_days}

    async def handle_export(self, method, parts, viewer, data, query):
        """GET export → the channels; GET export/<id>?format=html|txt → {filename, content}. Even players
        who were banned or left can export what they could see (only owners: channels they never joined)."""
        store = self.store
        if len(parts) == 1:
            return self.export_list(viewer)
        channel = self.channel_or_404(parts[1])
        fmt = query.get("format", "html")
        if fmt not in ("html", "txt"):
            raise self.error(400, "格式只能是 html 或 txt")
        start, end, ok = 0.0, 0.0, False
        if channel["kind"] == "dm":
            ok = viewer.name.casefold() in (channel["a"], channel["b"])
        else:
            member = store.member(channel["id"], viewer.name)
            if member is not None:
                ok = True
                end = member["banned_at"] or 0
                if channel["kind"] == "team":
                    start = member["joined"] if member["left_at"] else 0
                    end = member["left_at"] or end
            if self.social_admin(viewer):
                ok, start, end = True, 0.0, 0.0
        if not ok:
            raise self.error(403, "你没有加入过这个频道")
        power = 100 if self.social_admin(viewer) else self.power(channel, viewer)
        rows = []
        for message in store.all_messages(channel["id"], from_time=start, until=end):
            if message["hidden"] and message["sender"] != viewer.name.casefold() and power < 50:
                continue
            message["server_name"] = self.module.server_name(message["server"]) if message["server"] else ""
            rows.append(message)
        title = f"{self.channel_title(channel, viewer.name)}（{viewer.name} 导出）"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if fmt == "txt":
            return {"filename": f"chat-{channel['id']}-{stamp}.txt", "type": "text/plain;charset=utf-8",
                    "content": rich.export_txt(title, rows)}
        return {"filename": f"chat-{channel['id']}-{stamp}.html", "type": "text/html;charset=utf-8",
                "content": rich.export_html(title, rows, viewer.name)}
