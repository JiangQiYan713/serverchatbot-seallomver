"""/api/audit: the sensitive-operation log (players: their own; OP: all;
owner: may delete)."""
from __future__ import annotations

from datetime import datetime

from aiohttp import web

from ..core.http import ApiError
from ..core.records import rank


class AuditRoutes:
    """Sensitive-operation log."""

    async def list_audit(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        scope = request.query.get("scope", "mine")
        if scope == "all" and rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 可以查看全部敏感操作记录")
        try:
            before = int(request.query.get("before", "0") or 0)
            limit = min(200, max(1, int(request.query.get("limit", "50") or 50)))
        except ValueError as error:
            raise ApiError(400, "参数无效") from error
        entries = self.store.audit_entries(
            about=None if scope == "all" else session.name,
            action=request.query.get("action", ""), before=before, limit=limit,
        )
        return web.json_response({"entries": entries, "canDelete": session.role == "owner"})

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
