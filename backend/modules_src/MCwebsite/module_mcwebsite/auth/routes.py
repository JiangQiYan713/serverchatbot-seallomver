"""/api/login, /api/guest, /api/logout, /api/me."""
from __future__ import annotations

import time

from aiohttp import web

from ..core.http import (
    COOKIE,
    GUEST_SESSIONS_PER_HOUR,
    LOGGER,
    PLAYER_NAME,
    ROLE_NAMES,
    ApiError,
)
from ..widgets.catalog import normalise_settings
from ..widgets.layout import COLUMNS


class AuthRoutes:
    """/api/login, /api/guest, /api/logout, /api/me."""

    async def login(self, request: web.Request) -> web.StreamResponse:
        data = await self._json(request)
        name = str(data.get("name", "")).strip()
        password = data.get("password", "")
        if not PLAYER_NAME.fullmatch(name) or not isinstance(password, str) or not password or len(password) > 256:
            raise ApiError(400, "请输入游戏名和密码")
        possible, reason = self.login_state()
        if not possible:
            raise ApiError(503, reason)
        ip = self.client_ip(request)
        since = time.time() - self.options.failure_window_seconds
        if (
            self.store.failures(ip=ip, since=since) >= self.options.max_failures_ip
            or self.store.failures(account=name, since=since) >= self.options.max_failures_account
        ):
            raise ApiError(429, f"失败次数过多，请 {self.options.failure_window_seconds // 60} 分钟后再试")
        server = self.auth_server()
        assert server is not None
        async with self._login_lock:  # one AuthMe check at a time
            result = await self._request(server["serverId"], "web.auth", {"player": name, "password": password})
        if not result.get("valid"):
            self.store.record_login(ip, name, False)
            LOGGER.info("网页登录失败：%s（%s）", name, ip)
            raise ApiError(401, "游戏名或密码错误" if result.get("registered") else "该游戏名还没有在服务器注册")
        info = await self._request(server["serverId"], "web.player", {"player": name})
        canonical = str(info.get("name") or name)
        api = self.minecraft()
        if self.options.require_binding and api.binding_for_player(server["serverId"], canonical) is None:
            raise ApiError(403, "该游戏账号还没有绑定 Matrix 账号，请先在游戏中用 /matrixbind 绑定")
        role = self._role_for({**info, "name": canonical})
        self.store.record_login(ip, canonical, True)
        token = self.store.create_session(canonical, str(info.get("uuid", "")), role, self.options.session_hours, ip)
        LOGGER.info("网页登录：%s（%s，%s）", canonical, ROLE_NAMES[role], ip)
        response = web.json_response({"ok": True})
        self._set_cookie(response, token, self.options.session_hours)
        return response

    async def guest(self, request: web.Request) -> web.StreamResponse:
        if not self.options.allow_guest:
            raise ApiError(403, "本站未开放游客访问")
        ip = self.client_ip(request)
        if self.store.recent_sessions(ip, "guest", 3600) >= GUEST_SESSIONS_PER_HOUR:
            raise ApiError(429, "游客登录太频繁，请稍后再试")
        token = self.store.create_session("游客", "", "guest", 12, ip)
        response = web.json_response({"ok": True})
        self._set_cookie(response, token, 12)
        return response

    async def logout(self, request: web.Request) -> web.StreamResponse:
        session = self._session(request)
        if session is not None:
            self.store.delete_session(session)
        response = web.json_response({"ok": True})
        response.del_cookie(COOKIE, path="/")
        return response

    async def me(self, request: web.Request) -> web.StreamResponse:
        session = self._session(request)
        possible, reason = self.login_state()
        base = {
            "title": self.options.title,
            "allowGuest": self.options.allow_guest,
            "passwordLogin": possible,
            "loginNotice": reason,
        }
        if session is None:
            return web.json_response({**base, "loggedIn": False})
        session = await self._refresh_role(session)
        visible = self.visible_widgets(session.role)
        saved = {} if session.guest else self.store.settings(session.name)
        return web.json_response({
            **base,
            "loggedIn": True,
            "name": session.name,
            "role": session.role,
            "roleName": ROLE_NAMES[session.role],
            "guest": session.guest,
            "widgets": [
                {"id": w.id, "title": w.title, "tier": w.tier, "description": w.description,
                 "minW": w.min_w, "minH": w.min_h, "w": w.w, "h": w.h}
                for w in visible
            ],
            "columns": COLUMNS,
            "settings": normalise_settings(saved, visible),
            "canSync": not session.guest,
            "feedbackUnread": self.feedback_unread(session),
            "birthdayToday": not session.guest and self.is_birthday(session.name),
            "share": self.options.share_enabled and (not session.guest or self.options.share_guest_download),
            "customCss": (
                {"allowed": self.options.allow_css, "maxBytes": self.options.max_css_bytes,
                 "library": self.options.css_library}
                if not session.guest else {"allowed": False}
            ),
        })


class SessionRoutes:
    """/api/sessions: the account's logins on other devices."""

    async def list_sessions(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        items = []
        for row in self.store.sessions_of(session.name):
            items.append({
                "id": row["token_hash"][:16], "current": row["token_hash"] == session.token_hash,
                "created": int(row["created"] * 1000), "lastSeen": int(row["last_seen"] * 1000),
                "expires": int(row["expires"] * 1000), "ip": row["ip"], "role": ROLE_NAMES.get(row["role"], row["role"]),
            })
        return web.json_response({"sessions": items})

    async def revoke_session(self, request: web.Request) -> web.StreamResponse:
        """DELETE /api/sessions/{id}; id "others" logs out every other device."""
        session = self._require(request, player=True)
        wanted = request.match_info["id"]
        if wanted == "others":
            count = self.store.delete_sessions_for(session.name, keep_hash=session.token_hash)
        else:
            match = next((row["token_hash"] for row in self.store.sessions_of(session.name)
                          if row["token_hash"].startswith(wanted) and len(wanted) == 16), None)
            if match is None:
                raise ApiError(404, "没有这个会话")
            if match == session.token_hash:
                raise ApiError(400, "当前会话请用“退出当前账号”")
            count = 1 if self.store.delete_session_hash(session.name, match) else 0
        self.store.audit(session.name, session.role, "session.revoke", ip=self.client_ip(request),
                         detail={"count": count})
        return web.json_response({"ok": True, "count": count})
