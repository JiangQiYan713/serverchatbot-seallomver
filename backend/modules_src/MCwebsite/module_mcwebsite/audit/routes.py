"""/api/audit: the sensitive-operation log (players: their own; OP: all;
owner: may delete)."""
from __future__ import annotations

import time
from datetime import datetime

from aiohttp import web

from ..core.http import ApiError, paging


class AuditRoutes:
    """Sensitive-operation log."""

    async def list_audit(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        scope = request.query.get("scope", "mine")
        if scope == "all":
            self.require_manage(session, "audit")
        about = None if scope == "all" else session.name
        action = request.query.get("action", "")
        if "page" in request.query:          # 查看更多: pages
            page, size = paging(request.query)
            entries = self.store.audit_entries(about=about, action=action, limit=size, offset=(page - 1) * size)
            return web.json_response({"entries": entries, "total": self.store.audit_count(about=about, action=action),
                                      "page": page, "size": size, "canDelete": session.owner})
        try:
            before = int(request.query.get("before", "0") or 0)
            limit = min(200, max(1, int(request.query.get("limit", "10") or 10)))
        except ValueError as error:
            raise ApiError(400, "参数无效") from error
        entries = self.store.audit_entries(about=about, action=action, before=before, limit=limit)
        extra = {"securityRecent": self.store.security_count(time.time() - 7 * 86400)} if scope == "all" else {}
        return web.json_response({"entries": entries, "total": self.store.audit_count(about=about, action=action),
                                  "canDelete": session.owner, **extra})

    async def list_logins(self, request: web.Request) -> web.StreamResponse:
        """GET /api/logins?page= &size=: all login attempts (网站状态 → 查看更多; owners)."""
        session = await self._refresh_role(self._require(request, player=True))
        if not session.owner:
            raise ApiError(403, "只有已提权的 owner 可以查看登录记录")
        page, size = paging(request.query)
        rows = [{**item, "at": int(item["at"] * 1000)} for item in self.store.recent_logins(size, (page - 1) * size)]
        return web.json_response({"entries": rows, "total": self.store.login_count(), "page": page, "size": size})

    async def delete_audit(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        if session.role != "owner":
            raise ApiError(403, "只有 owner 可以删除敏感操作记录")
        data = await self._json(request)
        ids = data.get("ids")
        before = data.get("before")
        if isinstance(ids, list) and ids and all(isinstance(i, int) for i in ids):
            removed = self.store.delete_audit(ids=ids[:500])
            detail = {"ids": ids[:500]}
        elif isinstance(before, str):
            try:
                moment = datetime.fromisoformat(before).timestamp()
            except ValueError as error:
                raise ApiError(400, "日期格式应为 YYYY-MM-DD") from error
            removed = self.store.delete_audit(before=moment)
            detail = {"before": before}
        else:
            raise ApiError(400, "请选择要删除的记录")
        self.store.audit(session.name, session.role, "audit.delete", ip=self.client_ip(request),
                         detail={**detail, "removed": removed})
        return web.json_response({"ok": True, "removed": removed})
