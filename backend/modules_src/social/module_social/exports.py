"""Chat exports (聊天记录导出): which conversations a player may export, and
the TXT / HTML file (mixed into SocialWeb)."""
from __future__ import annotations

import time
from typing import Any

from . import rich
from .store import PUBLIC_CHANNEL


class ExportRoutes:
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
