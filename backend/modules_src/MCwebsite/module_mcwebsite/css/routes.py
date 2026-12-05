"""/api/css (the stylesheet in use) and the public CSS library."""
from __future__ import annotations

import re
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session, rank
from .store import CATEGORIES

_NAME = re.compile(r"[^\x00-\x1f\x7f<>]{2,32}")


class CssRoutes:
    """Own CSS, public library, and which one a player uses (settings "css")."""

    def _css_choice(self, name: str) -> str:
        choice = self.store.settings(name).get("css")
        return choice if isinstance(choice, str) else "private"

    def _active_css(self, session: Session | None) -> str:
        if session is None or session.guest or not self.options.allow_css:
            return ""
        choice = self._css_choice(session.name)
        if choice == "none":
            return ""
        if choice.startswith("public:") and self.options.css_library:
            entry = self.store.css_entry(int(choice.split(":", 1)[1]))
            return entry["css"] if entry else ""
        return self.store.css(session.name)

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

    # ------------------------------------------------------------- own CSS

    async def get_css(self, request: web.Request) -> web.StreamResponse:
        css = self._active_css(self._session(request))
        return web.Response(text=css, content_type="text/css", headers={"Cache-Control": "no-store"})

    async def my_css(self, request: web.Request) -> web.StreamResponse:
        session = self._css_session(request)
        return web.json_response({"css": self.store.css(session.name), "choice": self._css_choice(session.name)})

    async def put_css(self, request: web.Request) -> web.StreamResponse:
        session = self._css_session(request)
        body = await request.read()
        if len(body) > self.options.max_css_bytes:
            raise ApiError(413, f"CSS 不能超过 {self.options.max_css_bytes // 1024} KB")
        try:
            css = body.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ApiError(400, "CSS 必须是 UTF-8 文本") from error
        self.store.save_css(session.name, self._check_css(css))
        return web.json_response({"ok": True})

    async def delete_css(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self.store.save_css(session.name, "")
        return web.json_response({"ok": True})

    async def use_css(self, request: web.Request) -> web.StreamResponse:
        """{"choice": "private" | "none" | "public:<id>"}."""
        session = self._css_session(request)
        choice = str((await self._json(request)).get("choice", ""))
        if choice.startswith("public:"):
            if not self.options.css_library or not choice[7:].isdigit() or self.store.css_entry(int(choice[7:])) is None:
                raise ApiError(404, "公共库里没有这份 CSS")
        elif choice not in {"private", "none"}:
            raise ApiError(400, "选择无效")
        settings = self.store.settings(session.name)
        settings["css"] = choice
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True, "choice": choice})

    # ------------------------------------------------------------ library

    def _library_session(self, request: web.Request) -> Session:
        session = self._css_session(request)
        if not self.options.css_library:
            raise ApiError(404, "本站未开放公共 CSS 库")
        return session

    def _entry_view(self, entry: dict[str, Any], session: Session) -> dict[str, Any]:
        return {
            "id": entry["id"], "name": entry["name"], "category": entry["category"],
            "categoryName": CATEGORIES.get(entry["category"], entry["category"]),
            "description": entry.get("description", ""), "author": entry["author"],
            "created": int(entry["created"] * 1000), "updated": int(entry["updated"] * 1000),
            "size": entry.get("size", len(entry.get("css", ""))),
            "mine": entry["author"] == session.name.casefold(),
            "canEdit": entry["author"] == session.name.casefold() or rank(session.role) >= rank("op"),
        }

    async def list_css_library(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        category = request.query.get("category", "")
        entries = [e for e in self.store.css_entries() if not category or e["category"] == category]
        limit = self.options.css_library_per_player
        return web.json_response({
            "entries": [self._entry_view(e, session) for e in entries],
            "categories": CATEGORIES, "choice": self._css_choice(session.name),
            "limit": None if rank(session.role) >= rank("op") else limit,
            "published": self.store.css_count_by(session.name),
        })

    async def css_library_file(self, request: web.Request) -> web.StreamResponse:
        self._library_session(request)
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None:
            raise ApiError(404, "公共库里没有这份 CSS")
        return web.Response(text=entry["css"], content_type="text/css", headers={"Cache-Control": "no-store"})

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
        if "css" in data:
            fields["css"] = self._check_css(str(data["css"]))
        return fields

    async def publish_css(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        data = await self._json(request)
        limit = self.options.css_library_per_player
        if rank(session.role) < rank("op") and self.store.css_count_by(session.name) >= limit:
            raise ApiError(409, f"每人最多发布 {limit} 份 CSS，请先删除或更新已发布的")
        if "css" not in data:
            data["css"] = self.store.css(session.name)  # publish my own stylesheet
        fields = self._clean_fields(data)
        if "name" not in fields or "category" not in fields:
            raise ApiError(400, "请填写名称并选择分类")
        if not fields["css"].strip():
            raise ApiError(400, "CSS 是空的")
        try:
            entry_id = self.store.add_css(fields["name"], fields["category"], fields.get("description", ""),
                                          fields["css"], session.name)
        except ValueError as error:
            raise ApiError(409, str(error)) from error
        self.store.audit(session.name, session.role, "css.publish", ip=self.client_ip(request),
                         detail={"id": entry_id, "name": fields["name"]})
        return web.json_response({"ok": True, "id": entry_id})

    async def _editable_entry(self, request: web.Request) -> tuple[Session, dict[str, Any]]:
        session = await self._refresh_role(self._library_session(request))
        entry = self.store.css_entry(int(request.match_info["id"]))
        if entry is None:
            raise ApiError(404, "公共库里没有这份 CSS")
        if entry["author"] != session.name.casefold() and rank(session.role) < rank("op"):
            raise ApiError(403, "只能修改自己发布的 CSS")
        return session, entry

    async def edit_css_entry(self, request: web.Request) -> web.StreamResponse:
        session, entry = await self._editable_entry(request)
        fields = self._clean_fields(await self._json(request))
        try:
            self.store.update_css(entry["id"], **fields)
        except ValueError as error:
            raise ApiError(409, str(error)) from error
        return web.json_response({"ok": True})

    async def delete_css_entry(self, request: web.Request) -> web.StreamResponse:
        session, entry = await self._editable_entry(request)
        self.store.delete_css(entry["id"])
        self.store.audit(session.name, session.role, "css.delete", target=entry["author"], ip=self.client_ip(request),
                         detail={"id": entry["id"], "name": entry["name"]})
        return web.json_response({"ok": True})
