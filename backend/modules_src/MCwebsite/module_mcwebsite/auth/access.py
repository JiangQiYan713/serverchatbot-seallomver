"""Who is asking: session cookie, required roles, role refresh from ops.json."""
from __future__ import annotations

import time
from typing import Any

from aiohttp import web

from ..core.http import (
    COOKIE,
    ROLE_REFRESH_SECONDS,
    ApiError,
)
from ..core.records import Session


class SessionAccess:
    """Who is asking: session cookie, required roles, role refresh from ops.json."""

    def _session(self, request: web.Request) -> Session | None:
        return self.store.session(request.cookies.get(COOKIE))

    def _require(self, request: web.Request, *, player: bool = False) -> Session:
        session = self._session(request)
        if session is None:
            raise ApiError(401, "请先登录")
        if player and session.guest:
            raise ApiError(403, "游客不能使用此功能，请用游戏账号登录")
        return session

    def _set_cookie(self, response: web.StreamResponse, token: str, hours: float) -> None:
        response.set_cookie(
            COOKIE, token, max_age=int(hours * 3600), path="/",
            secure=True, httponly=True, samesite="Strict",
        )

    def _role_for(self, info: dict[str, Any]) -> str:
        if not info.get("op"):
            return "player"
        return "owner" if str(info.get("name", "")).casefold() in self.options.owners else "op"

    async def _refresh_role(self, session: Session) -> Session:
        if session.guest or time.time() - session.role_checked < ROLE_REFRESH_SECONDS:
            return session
        server = self.auth_server()
        if server is None:
            return session
        try:
            info = await self._request(server["serverId"], "web.player", {"player": session.name})
        except ApiError:
            return session
        role = self._role_for({**info, "name": session.name})
        self.store.set_role(session, role)
        return self.store.session_by_hash(session.token_hash) or session
