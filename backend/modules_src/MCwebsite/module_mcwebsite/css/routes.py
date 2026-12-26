"""/api/css: the stylesheet in use, the player's three CSS slots and the public CSS library.

Every player has three slots of their own CSS; exactly one is in use (an empty
slot in use means the default look). Slots are edited, downloaded, enabled and
offered to the public library ("请求上传", reviewed by an OP). The public
library cannot be used or edited directly: an entry is previewed, then loaded
into a slot (overwriting it). The library also lists the three built-in looks
跟随系统 / 浅色 / 深色, which replaced the theme choice of 网页风格设计.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session
from .builtin import BUILTINS, builtin_entry, declarations
from .check import check_css, known_names, site_files
from .meta import css_meta
from .store import CATEGORIES

_NAME = re.compile(r"[^\x00-\x1f\x7f<>]{2,32}")
SLOTS = (1, 2, 3)
_SOURCE = re.compile(r"public:\d{1,9}|builtin:[a-z]{1,16}")


class CssRoutes:
    """Own CSS (slots), public library, and which slot a player uses (settings "css")."""

    # ------------------------------------------------------------- state

    def _css_state(self, name: str) -> tuple[dict[int, dict[str, Any]], int]:
        """(slots, active slot). The first call for an account moves the old
        single CSS, the public entry it used and the old theme setting into
        slots (2.0.0-alpha.2)."""
        settings = self.store.settings(name)
        slots = self.store.css_slots(name)
        choice = settings.get("css")
        if settings.get("cssSlots") and isinstance(choice, str) and choice.startswith("slot:"):
            return slots, int(choice[5:]) if choice[5:] in {"1", "2", "3"} else 1
        free = [n for n in SLOTS if n not in slots]
        active = 0
        own = self.store.css(name)
        if own.strip() and 1 in free:
            self.store.save_css_slot(name, 1, css=own, title="我的 CSS")
            free.remove(1)
            if choice in (None, "private"):
                active = 1
        if isinstance(choice, str) and choice.startswith("public:") and choice[7:].isdigit() and free:
            entry = self.store.css_entry(int(choice[7:]))
            if entry is not None:
                slot = free.pop(0)
                self.store.save_css_slot(name, slot, css=entry["css"], title=entry["name"], source=choice)
                active = slot
        theme = settings.get("theme")
        if theme in ("light", "dark"):
            builtin = BUILTINS[theme]
            if active:   # the old theme sat under the CSS in use: keep both
                current = self.store.css_slots(name)[active]
                self.store.save_css_slot(name, active, css=builtin["css"] + "\n" + current["css"],
                                         title=current["title"], source=current["source"])
            elif free:
                active = free.pop(0)
                self.store.save_css_slot(name, active, css=builtin["css"], title=builtin["name"],
                                         source=f"builtin:{theme}")
        if not active:
            active = free[0] if free else 1
        settings.update({"css": f"slot:{active}", "cssSlots": 1, "theme": "auto"})
        self.store.save_settings(name, settings)
        return self.store.css_slots(name), active

    def _active_css(self, session: Session | None) -> str:
        if session is None or session.guest or not self.options.allow_css:
            return ""
        slots, active = self._css_state(session.name)
        return slots.get(active, {}).get("css", "")

    def _css_visible(self, entry: dict[str, Any], session: Session) -> bool:
        """Entries waiting for review are seen only by their author and reviewers."""
        return bool(entry.get("approved", 1)) or entry["author"] == session.name.casefold() \
            or self.can_manage(session, "css")

    def _check_css(self, text: str) -> str:
        if len(text.encode("utf-8")) > self.options.max_css_bytes:
            raise ApiError(413, f"CSS 不能超过 {self.options.max_css_bytes // 1024} KB")
        # The stylesheet is served as text/css under a strict CSP; this only
        # stops it from closing a <style> element if someone ever inlines it.
        if "</" in text.replace("<\\/", ""):
            raise ApiError(400, "CSS 中不能包含 </")
        return text

    def _css_session(self, request: web.Request) -> Session:
        session = self._require(request, player=True)
        if not self.options.allow_css:
            raise ApiError(403, "本站未开放自定义 CSS")
        return session

    def _source_name(self, source: str) -> str:
        if source.startswith("builtin:") and source[8:] in BUILTINS:
            return f"内置 · {BUILTINS[source[8:]]['name']}"
        if source.startswith("public:") and source[7:].isdigit():
            entry = self.store.css_entry(int(source[7:]))
            return f"公共库 · {entry['name']}" if entry else "公共库（已删除）"
        return ""

    def css_overview(self, session: Session) -> dict[str, Any]:
        """Slots, the one in use and the global gap setting (the CSS widget's data)."""
        slots, active = self._css_state(session.name)
        settings = self.store.settings(session.name)
        layout = settings.get("layout") if isinstance(settings.get("layout"), dict) else {}
        own_entries = {}
        for slot in slots.values():
            source = slot["source"]
            if source.startswith("public:") and source[7:].isdigit():
                entry = self.store.css_entry(int(source[7:]))
                if entry and (entry["author"] == session.name.casefold() or self.can_manage(session, "css")):
                    own_entries[source] = entry["name"]
        return {
            "slots": [{
                **self._slot_tracking(session, slots.get(n)),
                "slot": n, "title": slots.get(n, {}).get("title", ""), "css": slots.get(n, {}).get("css", ""),
                "meta": css_meta(slots.get(n, {}).get("css", "")),
                "size": len(slots.get(n, {}).get("css", "").encode("utf-8")),
                "source": slots.get(n, {}).get("source", ""),
                "sourceName": self._source_name(slots.get(n, {}).get("source", "")),
                "canUpdateSource": own_entries.get(slots.get(n, {}).get("source", "")),
                "updated": int(slots[n]["updated"] * 1000) if n in slots else None,
                "empty": not slots.get(n, {}).get("css", "").strip(),
            } for n in SLOTS],
            "active": active,
            "gap": layout.get("gap") is not False,
            "maxBytes": self.options.max_css_bytes,
            "library": self.options.css_library,
            "review": self.options.css_library_review,
            "maxPending": None if self.can_manage(session, "css") else self.options.css_pending_per_player,
            "pending": self.store.css_pending_by(session.name),
        }

    def _slot(self, request: web.Request) -> int:
        slot = int(request.match_info["slot"])
        if slot not in SLOTS:
            raise ApiError(404, "槽位只有 1–3")
        return slot

    # ------------------------------------------------------------- own CSS

    async def get_css(self, request: web.Request) -> web.StreamResponse:
        css = self._active_css(self._session(request))
        return web.Response(text=css, content_type="text/css", headers={"Cache-Control": "no-store"})

    async def css_slots(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._css_session(request))
        return web.json_response(self.css_overview(session))

    async def save_css_slot(self, request: web.Request) -> web.StreamResponse:
        """PUT {"css", "title"}: saves the slot (its source is kept)."""
        session = await self._refresh_role(self._css_session(request))
        slot = self._slot(request)
        data = await self._json(request)
        css = self._check_css(str(data.get("css", "")))
        title = " ".join(str(data.get("title", "")).split())[:32]
        slots, _active = self._css_state(session.name)
        source = slots.get(slot, {}).get("source", "")
        self.store.save_css_slot(session.name, slot, css=css, title=title, source=source)
        return web.json_response({"ok": True, **self.css_overview(session)})

    async def clear_css_slot(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._css_session(request))
        slot = self._slot(request)
        self._css_state(session.name)
        self.store.clear_css_slot(session.name, slot)
        return web.json_response({"ok": True, **self.css_overview(session)})

    async def enable_css_slot(self, request: web.Request) -> web.StreamResponse:
        """Uses this slot; an empty slot means the default look."""
        session = await self._refresh_role(self._css_session(request))
        slot = self._slot(request)
        self._css_state(session.name)
        settings = self.store.settings(session.name)
        settings["css"] = f"slot:{slot}"
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True, **self.css_overview(session)})

    def _library_css(self, source: str, session: Session) -> tuple[str, str]:
        """(css, name) of a public entry or built-in look."""
        if not _SOURCE.fullmatch(source):
            raise ApiError(400, "来源无效")
        if source.startswith("builtin:"):
            builtin = BUILTINS.get(source[8:])
            if builtin is None:
                raise ApiError(400, "来源无效")
            return builtin["css"], builtin["name"]
        if not self.options.css_library:
            raise ApiError(404, "本站未开放公共 CSS 库")
        entry = self.store.css_entry(int(source[7:]))
        if entry is None or not self._css_visible(entry, session):
            raise ApiError(404, "公共库里没有这份 CSS")
        return entry["css"], entry["name"]

    def _source_entry(self, source: str) -> dict[str, Any] | None:
        """What a slot was loaded from, as a library entry (css, name, approved, revision,
        updated): a public entry, or a built-in look (whose revision rises when it changes)."""
        if source.startswith("public:") and source[7:].isdigit():
            return self.store.css_entry(int(source[7:]))
        if source.startswith("builtin:") and source[8:] in BUILTINS:
            return builtin_entry(source[8:])
        return None

    def _slot_tracking(self, session: Session, slot: dict[str, Any] | None) -> dict[str, Any]:
        """A slot loaded from the library: is a newer revision there (and not skipped / muted)?"""
        if slot is None:
            return {"update": None, "noUpdates": False}
        entry = self._source_entry(slot.get("source", ""))
        if entry is None:
            return {"update": None, "noUpdates": False}
        if not entry["approved"]:
            return {"update": None, "noUpdates": bool(slot.get("no_updates"))}
        revision = int(entry.get("revision") or 1)
        if slot["css"] == entry["css"]:
            if int(slot.get("source_revision") or 0) != revision:   # the same content (e.g. the author's own update)
                self.store.set_css_slot_tracking(session.name, int(slot["slot"]), source_revision=revision)
            return {"update": None, "noUpdates": bool(slot.get("no_updates"))}
        newer = revision > int(slot.get("source_revision") or 0)
        offered = newer and not slot.get("no_updates") and int(slot.get("skip_revision") or 0) != revision
        return {"noUpdates": bool(slot.get("no_updates")),
                "update": {"revision": revision, "name": entry["name"], "updated": int(entry["updated"] * 1000),
                           "meta": css_meta(entry["css"])} if offered else None}

    async def css_slot_source(self, request: web.Request) -> web.StreamResponse:
        """POST {"action": "update" | "skip" | "mute" | "unmute"}: a newer revision of the public
        CSS this slot was loaded from: load it (overwrites the slot), ignore this one, or stop
        offering updates for this slot."""
        session = await self._refresh_role(self._css_session(request))
        slot = self._slot(request)
        action = str((await self._json(request)).get("action", ""))
        slots, _active = self._css_state(session.name)
        current = slots.get(slot)
        source = (current or {}).get("source", "")
        entry = self._source_entry(source)
        if current is None or entry is None:
            raise ApiError(404, "这个槽位不是从公共库里加载的，或那一份已被删除")
        revision = int(entry.get("revision") or 1)
        if action == "update":
            if not entry["approved"]:
                raise ApiError(409, "这份 CSS 还在审核中")
            self.store.save_css_slot(session.name, slot, css=entry["css"], title=entry["name"], source=source)
            self.store.set_css_slot_tracking(session.name, slot, source_revision=revision, skip_revision=0)
        elif action == "skip":
            self.store.set_css_slot_tracking(session.name, slot, skip_revision=revision)
        elif action in ("mute", "unmute"):
            self.store.set_css_slot_tracking(session.name, slot, no_updates=int(action == "mute"))
        else:
            raise ApiError(400, "操作无效")
        return web.json_response({"ok": True, **self.css_overview(session)})

    async def css_example(self, request: web.Request) -> web.StreamResponse:
        """示例 CSS with the @mcweb-css header filled with this website's versions."""
        self._css_session(request)
        text = (self.web_root / "assets" / "css-demo.css").read_text(encoding="utf-8")
        modules = [f"MCwebsite {self.version}"] + [
            f"{getattr(e, 'name', '?')} {getattr(e, 'version', '') or '?'}" for e in self.website_api.extensions()]
        from app import __version__ as shell
        text = (text.replace("{{web_version}}", str(self.version)).replace("{{shell_version}}", str(shell))
                .replace("{{modules}}", ", ".join(modules)).replace("{{date}}", time.strftime("%Y-%m-%d"))
                .replace("{{light_variables}}", declarations(False, comments=True))
                .replace("{{dark_variables_indented}}", declarations(True, "    "))
                .replace("{{dark_variables}}", declarations(True)))
        return web.Response(text=text, content_type="text/css", charset="utf-8",
                            headers={"Content-Disposition": "attachment; filename*=UTF-8''example.css"})

    async def load_css_slot(self, request: web.Request) -> web.StreamResponse:
        """{"from": "public:<id>" | "builtin:<key>"}: overwrites the slot."""
        session = await self._refresh_role(self._css_session(request))
        slot = self._slot(request)
        source = str((await self._json(request)).get("from", ""))
        css, name = self._library_css(source, session)
        self._css_state(session.name)
        self.store.save_css_slot(session.name, slot, css=css, title=name, source=source)
        entry = self._source_entry(source)
        self.store.set_css_slot_tracking(session.name, slot, source_revision=int((entry or {}).get("revision") or 0),
                                         skip_revision=0, no_updates=0)
        return web.json_response({"ok": True, **self.css_overview(session)})

    async def save_css_gap(self, request: web.Request) -> web.StreamResponse:
        """{"gap": bool}: the global space between widgets and grid lines (moved
        here from 网页风格设计); widgets set to their own value keep it."""
        session = self._css_session(request)
        gap = (await self._json(request)).get("gap")
        if not isinstance(gap, bool):
            raise ApiError(400, "gap 必须是 true / false")
        settings = self.store.settings(session.name)
        layout = settings.get("layout") if isinstance(settings.get("layout"), dict) else None
        if layout is None:
            from ..widgets.layout import default_layout
            layout = default_layout()
        layout["gap"] = gap
        settings["layout"] = layout
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True, "gap": gap})

    async def publish_css_slot(self, request: web.Request) -> web.StreamResponse:
        """请求上传: {"name", "category", "description", "update": bool}. With
        update the slot's own public entry (the one it was loaded from or
        uploaded to) gets the new content; otherwise a new entry is created.
        Players' uploads wait for an OP; each player may have at most
        customization.max_pending_per_player waiting at a time."""
        session = await self._refresh_role(self._library_session(request))
        slot = self._slot(request)
        data = await self._json(request)
        slots, _active = self._css_state(session.name)
        css = slots.get(slot, {}).get("css", "")
        if not css.strip():
            raise ApiError(400, "这个槽位是空的")
        self._check_css(css)
        is_op = self.can_manage(session, "css")
        review = self.options.css_library_review and not is_op
        limit = self.options.css_pending_per_player
        if review and self.store.css_pending_by(session.name) >= limit:
            raise ApiError(409, f"你已有 {limit} 份 CSS 在等待审核，请等审核后再上传")
        source = slots[slot]["source"]
        if data.get("update"):
            entry = self.store.css_entry(int(source[7:])) if source.startswith("public:") and source[7:].isdigit() else None
            if entry is None:
                raise ApiError(404, "这个槽位不是从公共库里加载的，或那一份已被删除")
            if entry["author"] != session.name.casefold() and not is_op:
                raise ApiError(403, "只能更新自己发布的 CSS")
            fields = self._clean_fields({k: data[k] for k in ("name", "category", "description") if k in data})
            return web.json_response(self._update_entry(request, session, entry, css, fields))
        fields = self._clean_fields(data)
        if "name" not in fields or "category" not in fields:
            raise ApiError(400, "请填写名称并选择分类")
        try:
            entry_id = self.store.add_css(fields["name"], fields["category"], fields.get("description", ""),
                                          css, session.name, approved=not review)
        except ValueError as error:
            raise ApiError(409, str(error)) from error
        self.store.set_css_slot_source(session.name, slot, f"public:{entry_id}")
        self.store.audit(session.name, session.role, "css.publish", ip=self.client_ip(request),
                         detail={"id": entry_id, "name": fields["name"], "approved": not review})
        return web.json_response({"ok": True, "id": entry_id, "approved": not review})

    def _update_entry(self, request: web.Request, session: Session, entry: dict[str, Any], css: str,
                      fields: dict[str, Any]) -> dict[str, Any]:
        """New content for a public entry (and maybe name / category / description). Players'
        changes of an approved entry wait for an OP; until then everybody gets the old content."""
        review = self.options.css_library_review and not self.can_manage(session, "css")
        if review and entry["approved"]:
            fields["pending_css"] = css   # the approved content stays in use until an OP approves
        else:
            fields["css"] = css
        try:
            self.store.update_css(entry["id"], **fields)
        except ValueError as error:
            raise ApiError(409, str(error)) from error
        self.store.audit(session.name, session.role, "css.publish", ip=self.client_ip(request),
                         detail={"id": entry["id"], "name": fields.get("name", entry["name"]), "update": True})
        return {"ok": True, "id": entry["id"], "approved": not review}

    async def update_css_entry(self, request: web.Request) -> web.StreamResponse:
        """信息 → 上传新版本 (author or OP): {"slot": 1–3} or {"css": text of a .css file}."""
        session, entry = await self._editable_entry(request)
        data = await self._json(request)
        if "slot" in data:
            slots, _active = self._css_state(session.name)
            if data["slot"] not in SLOTS:
                raise ApiError(400, "槽位只有 1–3")
            css = slots.get(data["slot"], {}).get("css", "")
        else:
            css = str(data.get("css", ""))
        if not css.strip():
            raise ApiError(400, "新版本是空的")
        self._check_css(css)
        review = self.options.css_library_review and not self.can_manage(session, "css")
        if review and entry["approved"] and entry.get("pending_css") is None \
                and self.store.css_pending_by(session.name) >= self.options.css_pending_per_player:
            raise ApiError(409, f"你已有 {self.options.css_pending_per_player} 份 CSS 在等待审核，请等审核后再上传")
        return web.json_response(self._update_entry(request, session, entry, css, {}))

    # ------------------------------------------------------------ 检查 CSS

    def _site_names(self):
        """Class names, ids and variables of the website's own files (cached 10 minutes)."""
        cached = getattr(self, "_site_names_cache", None)
        if cached and time.monotonic() - cached[0] < 600:
            return cached[1]
        roots = [self.web_root / "assets"] + [
            Path(d) for e in self.website_api.extensions() if (d := getattr(e, "static_dir", None))]
        site = known_names(site_files(roots))
        self._site_names_cache = (time.monotonic(), site)
        return site

    def css_check(self, css: str) -> dict[str, Any]:
        return check_css(css, str(self.version), self._site_names())

    async def check_css_text(self, request: web.Request) -> web.StreamResponse:
        """POST {"css"}: 检查 (the slot editor's button)."""
        self._css_session(request)
        css = str((await self._json(request)).get("css", ""))
        self._check_css(css)
        return web.json_response(self.css_check(css))

    async def css_entry_info(self, request: web.Request) -> web.StreamResponse:
        """信息: the entry, its @mcweb-css block, 检查 of its content (and of the change waiting
        for review, for its author and OPs), and whether this player may download / update it."""
        session = await self._refresh_role(self._library_session(request))
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None or not self._css_visible(entry, session):
            raise ApiError(404, "公共库里没有这份 CSS")
        view = self._entry_view(entry, session)
        result = {**view, "check": self.css_check(entry["css"]), "canDownload": view["canEdit"],
                  "pendingCheck": None}
        if entry.get("pending_css") is not None and view["canEdit"]:
            result["pendingCheck"] = self.css_check(entry["pending_css"])
        return web.json_response(result)

    # ------------------------------------------------------------ library

    def _library_session(self, request: web.Request) -> Session:
        session = self._css_session(request)
        if not self.options.css_library:
            raise ApiError(404, "本站未开放公共 CSS 库")
        return session

    def _entry_view(self, entry: dict[str, Any], session: Session) -> dict[str, Any]:
        mine = entry["author"] == session.name.casefold()
        is_op = self.can_manage(session, "css")
        return {
            "id": entry["id"], "key": f"public:{entry['id']}", "url": f"/api/css/library/{entry['id']}.css",
            "name": entry["name"], "category": entry["category"],
            "categoryName": CATEGORIES.get(entry["category"], entry["category"]),
            "description": entry.get("description", ""), "author": entry["author"],
            "created": int(entry["created"] * 1000), "updated": int(entry["updated"] * 1000),
            "size": entry.get("size", len(entry.get("css", ""))),
            "mine": mine, "canEdit": mine or is_op,
            "approved": bool(entry.get("approved", 1)),
            "pendingChange": bool(entry.get("has_pending", entry.get("pending_css") is not None)),
            "revision": int(entry.get("revision") or 1),
            "meta": css_meta(entry.get("head", entry.get("css", ""))),
            "canReview": is_op, "builtin": False,
        }

    @staticmethod
    def _builtin_views() -> list[dict[str, Any]]:
        return [{
            "id": key, "key": f"builtin:{key}", "url": f"/api/css/builtin/{key}.css", "name": item["name"],
            "category": item["category"], "categoryName": CATEGORIES[item["category"]],
            "description": item["description"], "author": "网站内置", "size": len(item["css"].encode("utf-8")),
            "mine": False, "canEdit": False, "approved": True, "pendingChange": False, "canReview": False,
            "builtin": True, "created": None, "updated": None,
        } for key, item in BUILTINS.items()]

    async def list_css_library(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._css_session(request))
        category = request.query.get("category", "")
        builtins = [b for b in self._builtin_views() if not category or b["category"] == category]
        entries: list[dict[str, Any]] = []
        if self.options.css_library:
            entries = [e for e in self.store.css_entries()
                       if (not category or e["category"] == category) and self._css_visible(e, session)]
            # waiting for review first (OPs see them all; players only their own)
            entries.sort(key=lambda e: 0 if not e["approved"] or e["has_pending"] else 1)
        is_op = self.can_manage(session, "css")
        return web.json_response({
            "entries": builtins + [self._entry_view(e, session) for e in entries],
            "review": self.options.css_library_review, "library": self.options.css_library,
            "pendingReview": self.store.css_pending_count() if is_op else None,
            "categories": CATEGORIES,
        })

    async def css_builtin_file(self, request: web.Request) -> web.StreamResponse:
        item = BUILTINS.get(request.match_info["key"])
        if item is None:
            raise ApiError(404, "没有这个内置外观")
        return web.Response(text=item["css"], content_type="text/css", headers={"Cache-Control": "no-cache"})

    async def css_library_file(self, request: web.Request) -> web.StreamResponse:
        """?pending=1: the new content waiting for review (author and OPs)."""
        session = await self._refresh_role(self._library_session(request))
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None or not self._css_visible(entry, session):
            raise ApiError(404, "公共库里没有这份 CSS")
        text = entry["css"]
        if request.query.get("pending") == "1" and entry.get("pending_css") is not None and (
                entry["author"] == session.name.casefold() or self.can_manage(session, "css")):
            text = entry["pending_css"]
        return web.Response(text=text, content_type="text/css", headers={"Cache-Control": "no-store"})

    def _clean_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if "name" in data:
            name = " ".join(str(data["name"]).split())
            if not _NAME.fullmatch(name):
                raise ApiError(400, "名称需要 2–32 个字符")
            fields["name"] = name
        if "category" in data:
            if data["category"] not in CATEGORIES:
                raise ApiError(400, "分类只能是 浅色 / 深色 / 其它")
            fields["category"] = data["category"]
        if "description" in data:
            fields["description"] = str(data["description"]).strip()[:200]
        return fields

    async def _editable_entry(self, request: web.Request) -> tuple[Session, dict[str, Any]]:
        session = await self._refresh_role(self._library_session(request))
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None:
            raise ApiError(404, "公共库里没有这份 CSS")
        if entry["author"] != session.name.casefold() and not self.can_manage(session, "css"):
            raise ApiError(403, "只能修改自己发布的 CSS")
        return session, entry

    async def edit_css_entry(self, request: web.Request) -> web.StreamResponse:
        """Name, category and description only: the content is changed by loading
        the entry into a slot, editing it there and uploading it again."""
        session, entry = await self._editable_entry(request)
        data = await self._json(request)
        if "css" in data:
            raise ApiError(400, "公共库里的 CSS 不能直接编辑：加载到槽位里修改后，再“请求上传”更新它")
        fields = self._clean_fields(data)
        try:
            self.store.update_css(entry["id"], **fields)
        except ValueError as error:
            raise ApiError(409, str(error)) from error
        return web.json_response({"ok": True})

    async def review_css_entry(self, request: web.Request) -> web.StreamResponse:
        """OP: {"approve": true} publishes the entry / its new content; false rejects it
        (a new entry is deleted, a change is dropped)."""
        session = await self._refresh_role(self._library_session(request))
        self.require_manage(session, "css")
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None:
            raise ApiError(404, "公共库里没有这份 CSS")
        approve = bool((await self._json(request)).get("approve"))
        if approve:
            self.store.approve_css(entry["id"])
        elif not entry["approved"]:
            self.store.delete_css(entry["id"])
        else:
            self.store.reject_css_change(entry["id"])
        self.store.audit(session.name, session.role, "css.approve" if approve else "css.reject", target=entry["author"],
                         ip=self.client_ip(request), detail={"id": entry["id"], "name": entry["name"]})
        return web.json_response({"ok": True})

    async def delete_css_entry(self, request: web.Request) -> web.StreamResponse:
        """Slots loaded from the entry keep their copy."""
        session, entry = await self._editable_entry(request)
        self.store.delete_css(entry["id"])
        self.store.audit(session.name, session.role, "css.delete", target=entry["author"], ip=self.client_ip(request),
                         detail={"id": entry["id"], "name": entry["name"]})
        return web.json_response({"ok": True})
