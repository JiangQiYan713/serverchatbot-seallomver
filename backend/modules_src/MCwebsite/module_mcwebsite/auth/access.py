"""Who is asking: session cookie, required roles, roles refreshed from every
server's op-list, owner elevation and the website-wide management areas."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from aiohttp import web

from ..core.http import (
    COOKIE,
    ROLE_REFRESH_SECONDS,
    ApiError,
)
from ..core.records import Session

#: Website-wide functions (not data of one server) and their names; who may
#: manage each is ``management.<area>`` (owner = elevated owners only, op =
#: also OPs of any server).
MANAGEMENT_AREAS = {
    "css": "CSS 公共库审核",
    "skins": "服务器皮肤库",
    "share": "文件分享管理",
    "birthdays": "生日管理",
    "feedback": "用户反馈处理",
    "audit": "全部敏感操作记录",
    "jcoin": "代币管理",
    "social": "社交管理",
}


class SessionAccess:
    """Who is asking: session cookie, required roles, roles from the op-lists."""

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

    # ------------------------------------------------------------ roles

    def owner_ids(self) -> frozenset[str]:
        """Case-folded names allowed to elevate (``owner id add``)."""
        return self.store.owner_keys()

    def is_owner_id(self, name: str) -> bool:
        return name.casefold() in self.owner_ids()

    @staticmethod
    def role_from(ops: frozenset[str] | set[str], elevated: bool) -> str:
        if elevated:
            return "owner"
        return "op" if ops else "player"

    async def op_servers(self, name: str, known: dict[str, dict[str, Any]] | None = None) -> frozenset[str]:
        """Servers whose op-list has ``name`` (asked of every data server's
        plugin; ``known`` = answers already in hand, by server)."""
        known = dict(known or {})

        async def ask(server_id: str) -> tuple[str, bool]:
            if server_id in known:
                return server_id, bool(known[server_id].get("op"))
            try:
                info = await self._request(server_id, "web.player", {"player": name}, timeout=5)
            except ApiError:
                return server_id, False
            if info.get("skinTexture"):
                self.remember_skin_texture(name, str(info["skinTexture"]))
            return server_id, bool(info.get("op"))

        answers = await asyncio.gather(*(ask(s["serverId"]) for s in self.data_servers()))
        return frozenset(sid for sid, op in answers if op)

    async def _refresh_role(self, session: Session, force: bool = False) -> Session:
        if session.guest:
            return session
        elevated = session.elevated and self.is_owner_id(session.name)
        # sessions from before 2.1.0 (role owner without elevation, op without the server list)
        # are checked at once: they must not keep owner rights until the next refresh
        consistent = (session.role == "owner") == elevated and not (session.role == "op" and not session.ops)
        if not force and consistent and elevated == session.elevated \
                and time.time() - session.role_checked < ROLE_REFRESH_SECONDS:
            return session
        if not self.data_servers():
            ops = session.ops   # no server to ask right now: keep what we knew
        else:
            ops = await self.op_servers(session.name)
        self.store.set_role(session, self.role_from(ops, elevated), ops, elevated)
        return self.store.session_by_hash(session.token_hash) or session

    # ------------------------------------------------------------ permission checks

    def can_manage(self, session: Session, area: str) -> bool:
        """Website-wide management: elevated owners, and OPs of any server
        where ``management.<area>`` is op."""
        if session.guest:
            return False
        if session.owner:
            return True
        return bool(session.ops) and self.options.management.get(area, "owner") == "op"

    def require_manage(self, session: Session, area: str) -> None:
        if not self.can_manage(session, area):
            who = "OP 或 owner" if self.options.management.get(area, "owner") == "op" else "已提权的 owner"
            raise ApiError(403, f"只有{who}可以管理{MANAGEMENT_AREAS.get(area, area)}")

    def require_server_op(self, session: Session, server_id: str) -> None:
        if not session.server_op(server_id):
            raise ApiError(403, "你不在这台服务器的 OP 列表里，不能管理它的数据")

    def op_server_list(self, session: Session, integration: str = "") -> list[dict[str, Any]]:
        """Data servers this session may manage."""
        return [s for s in self.data_servers(integration) if session.server_op(s["serverId"])]
