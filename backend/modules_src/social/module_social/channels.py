"""Channels: the public channel (id 1), team channels and private messages
between friends (the rules and messages; the DM list is in dms.py, red packets in
packets.py, exports in exports.py).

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

from . import guard, rich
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
            "server": message["server"], **self._server_label(message["server"]),
            "canEdit": mine and not message["deleted"] and message["kind"] == "text",
            "canDelete": mine and not message["deleted"] and message["kind"] in ("text", "redpacket"),
            "canHide": not mine and power >= 50 and message["kind"] in ("text", "game", "redpacket")
            and power > self._sender_power(channel, message["sender"], powers),
            "hasHistory": bool(message["edited"] or message["deleted"] or message["hidden"]),
        }
        if message["kind"] == "redpacket" and extra.get("packet"):
            view["packet"] = self.packet_summary(int(extra["packet"]), viewer.name)
        return view

    def _server_label(self, server_id: str) -> dict[str, Any]:
        """Where a game message came from: the server's name (kept while it is offline; a server
        the backend no longer knows is "OfflineServer") and whether it is connected now."""
        if not server_id:
            return {"serverName": "", "serverOnline": False}
        known = self.module.server_directory().get(server_id)
        return {"serverName": str(known.get("displayName") or server_id) if known else "OfflineServer",
                "serverOnline": bool(known and known.get("online"))}

    def _sender_power(self, channel: dict[str, Any], sender: str, powers: dict[str, int] | None) -> int:
        if powers is None:
            return self.power_of(channel, sender)
        if sender not in powers:
            powers[sender] = self.power_of(channel, sender)
        return powers[sender]

    def public_group(self, channel: dict[str, Any], source: dict[str, Any]) -> tuple[str, list[str] | None]:
        """(relay group, message routes) a request on the public channel is about (?group= / "group"):
        one view per 互通组 (1.7); other channels: ("", None)."""
        if channel["kind"] != "public":
            return "", None
        wanted = str(source.get("group") or "")
        ids = [g["id"] for g in self.module.channel_groups()]
        group = wanted if wanted in ids else self.module.default_group()
        return group, self.module.group_routes(group)

    def last_read(self, channel: dict[str, Any], viewer: Any, group: str) -> int:
        """The viewer's read position in one relay group's view (1.7.1); before that one position was
        shared by every group, used until the group is read once."""
        position = self.store.group_read(channel["id"], viewer.name, group)
        if position is not None:
            return position
        member = self.store.member(channel["id"], viewer.name)
        return member["last_read"] if member else 0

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
            groups = self.module.channel_groups()
            state["groups"] = [{**g, "unread": store.unread(channel["id"], viewer.name, self.last_read(channel, viewer, g["id"]),
                                                            self.module.group_routes(g["id"]))
                                if allowed and len(groups) > 1 else 0} for g in groups]
            minecraft = self.module.minecraft()
            state["canRenameGroups"] = self.is_owner(viewer) and minecraft is not None and hasattr(minecraft, "rename_group")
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
                position = int(data.get("id") or 0)
                if channel["kind"] == "public":
                    group, _routes = self.public_group(channel, data)
                    store.set_group_read(channel["id"], viewer.name, group, position)
                else:
                    store.set_member(channel["id"], viewer.name, last_read=position)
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
        group, routes = self.public_group(channel, query)
        rows = store.messages(channel["id"], after=after, before=before, since=since, limit=MAX_PAGE,
                              until=until, from_time=from_time, routes=routes)
        # the first load also says where the viewer had read to (1.8.0: the "新消息" marker)
        last_read = self.last_read(channel, viewer, group) if not (after or before or since) else None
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
        result = {"messages": views, "removed": gone, "now": int(now * 1000), "more": len(rows) == MAX_PAGE and not since,
                  "channel": self.channel_state(channel, viewer)}
        if last_read is not None:
            result["lastRead"] = last_read
        return result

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
        _group, routes = self.public_group(channel, query)
        message = store.message(target)
        if routes is not None and message is not None and message["channel_id"] == channel["id"] and message["route"] not in routes:
            raise self.error(409, "这条消息在另一个互通组的频道里")
        before = store.messages(channel["id"], before=target + 1, limit=51, until=until, from_time=from_time, routes=routes)
        after = store.messages(channel["id"], after=target, limit=50, until=until, from_time=from_time, routes=routes)
        rows = before + after
        first = rows[0]["id"] if rows else target
        last = rows[-1]["id"] if rows else target
        return {"messages": self._views(channel, viewer, rows), "now": int(time.time() * 1000),
                "older": store.has_messages(channel["id"], below=first, routes=routes),
                "newer": store.has_messages(channel["id"], above=last, until=until, routes=routes),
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
        _group, routes = self.public_group(channel, query)
        rows = store.search_messages(channel["id"], sender=sender, text=text, kind=kind, start=stamp("from"),
                                     end=stamp("to"), until=until, limit=201, routes=routes)
        views = self._views(channel, viewer, rows[:200], blocked=False)
        return {"messages": views, "more": len(rows) > 200}

    def _script_alert(self, viewer: Any, raw: Any, channel: dict[str, Any]) -> None:
        """1.9: HTML that tried to run code in others' browsers. The message still goes out as usual (the
        allow-list has already taken the script out), so the sender sees nothing; the team gets a silent alert."""
        tried = guard.script_attempt(raw)
        website = self.module.website()
        if tried and website is not None and hasattr(website, "security_alert"):
            where = "私信" if channel["kind"] == "dm" else f"频道 {channel.get('name') or channel['id']}"
            website.security_alert("xss", viewer.name, {"where": where, "found": tried, "text": guard.snippet(str(raw))},
                                   ip=getattr(viewer, "ip", ""))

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
        if "html" in data:
            self._script_alert(viewer, data.get("html"), channel)
        if channel["kind"] == "public" and store.member(channel["id"], viewer.name) is None:
            store.join(channel["id"], viewer.name)
        group, _routes = self.public_group(channel, data)
        message_id = store.add_message(channel["id"], viewer.name, "text", html, plain, route=group)
        if channel["kind"] == "public":
            store.set_group_read(channel["id"], viewer.name, group, message_id)
        else:
            store.set_member(channel["id"], viewer.name, last_read=message_id)
        if channel["kind"] == "public":
            self.module.context.spawn(self.module.say_in_game(viewer.name, html, group))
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
            self._script_alert(viewer, data.get("html"), channel)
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

    async def handle_groups(self, method, parts, viewer, data, query):
        """GET: the relay groups; PUT {"id", "name"} (owner): a group's display name ("" = its id)."""
        if method == "PUT":
            if not self.is_owner(viewer):
                raise self.error(403, "只有 owner 可以修改互通组名称")
            minecraft = self.module.minecraft()
            if minecraft is None or not hasattr(minecraft, "rename_group"):
                raise self.error(404, "需要 module_MCserver 1.9.0+ 才能修改互通组名称")
            group_id, name = str(data.get("id") or ""), str(data.get("name") or "").strip()
            try:
                minecraft.rename_group(group_id, name)
            except ValueError as error:
                raise self.error(400, str(error)) from error
            self.audit(viewer, "social.group", group_id, {"name": name})
        elif method != "GET":
            raise self.error(405, "不支持")
        return {"groups": self.module.channel_groups()}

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
        return {"servers": [{"id": sid, "name": self.module.server_name(sid), "connected": sid in connected,
                             "group": self.module.server_group(sid), **values}
                            for sid, values in sorted(bridge.items())],
                "groups": self.module.channel_groups(),
                "canRenameGroups": self.is_owner(viewer) and hasattr(self.module.minecraft() or object(), "rename_group")}
