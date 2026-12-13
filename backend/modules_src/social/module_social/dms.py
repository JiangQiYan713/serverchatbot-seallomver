"""Private messages (私信): the conversation list (pinned first, then by the newest
message; always with the conversation with oneself) and /dm/<name> (mixed into SocialWeb)."""
from __future__ import annotations

from typing import Any


class DmRoutes:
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
