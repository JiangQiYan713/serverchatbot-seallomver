"""/api/login, /api/guest, /api/logout, /api/me."""
from __future__ import annotations

import time

from aiohttp import web

from ..ext.registry import VISIT_EVERY
from ..core.http import (
    COOKIE,
    GUEST_SESSIONS_PER_HOUR,
    LOGGER,
    PLAYER_NAME,
    ROLE_NAMES,
    ApiError,
)
from ..widgets.catalog import normalise_settings
from .access import MANAGEMENT_AREAS
from .captcha import Captchas, verify_external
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
            or self.store.failures(ip=ip, account=name, since=since) >= self.options.max_failures_account
        ):
            raise ApiError(429, f"失败次数过多，请 {self.options.failure_window_seconds // 60} 分钟后再试")
        # 2.11.0-beta.11: someone else failing for this account (or this IP failing) only asks for a captcha,
        # so nobody can lock another player out by typing wrong passwords for their name
        if self.needs_captcha(ip, name, since):
            captcha = data.get("captcha")
            if self.needs_external(ip):          # 2.11.0-beta.12: Turnstile / reCAPTCHA
                if not isinstance(captcha, dict) or not captcha.get("token"):
                    raise ApiError(428, "请完成人机验证")
                verdict = await verify_external(self.options.external_captcha, self.options.external_captcha_secret,
                                                captcha.get("token"), ip)
                if verdict is None:
                    raise ApiError(503, "人机验证服务暂时连不上，请稍后再试")
                if not verdict:
                    raise ApiError(428, "人机验证没有通过，请重试")
            else:
                if not isinstance(captcha, dict) or not captcha.get("answer"):
                    raise ApiError(428, "请输入验证码")
                if not self.captchas.check(captcha.get("id"), captcha.get("answer"), ip):
                    raise ApiError(428, "验证码错误，请重新输入")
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
        ops = await self.op_servers(canonical, {server["serverId"]: info})
        role = self.role_from(ops, False)   # owners elevate later with a token from the backend
        self.store.record_login(ip, canonical, True)
        token = self.store.create_session(canonical, str(info.get("uuid", "")), role, self.options.session_hours, ip,
                                          ops)
        LOGGER.info("网页登录：%s（%s，%s）", canonical, ROLE_NAMES[role], ip)
        self.note_visit(canonical, force=True)
        response = web.json_response({"ok": True})
        self._set_cookie(response, token, self.options.session_hours)
        return response

    @property
    def captchas(self) -> Captchas:
        if "_captchas" not in self.__dict__:
            self.__dict__["_captchas"] = Captchas()
        return self.__dict__["_captchas"]

    def needs_captcha(self, ip: str, name: str | None = None, since: float | None = None) -> bool:
        limit = self.options.captcha_after
        if limit <= 0:
            return False
        since = time.time() - self.options.failure_window_seconds if since is None else since
        return (self.store.failures(ip=ip, since=since) >= limit
                or (name is not None and self.store.failures(account=name, since=since) >= limit))

    def needs_external(self, ip: str) -> bool:
        """2.11.0-beta.12: this IP answered too many of the site's captchas wrong: Turnstile / reCAPTCHA instead."""
        if not self.options.external_captcha:
            return False
        return self.captchas.wrong(ip, time.time() - max(3600, self.options.failure_window_seconds)) \
            >= self.options.external_captcha_after

    async def captcha(self, request: web.Request) -> web.StreamResponse:
        """GET /api/captcha: a new login captcha {id, image}, or {external: {provider, siteKey}}."""
        ip = self.client_ip(request)
        if self.needs_external(ip):
            return web.json_response({"external": {"provider": self.options.external_captcha,
                                                   "siteKey": self.options.external_captcha_site_key}},
                                     headers={"Cache-Control": "no-store"})
        issued = self.captchas.issue(ip)
        if issued is None:
            raise ApiError(429, "验证码请求太频繁，请稍后再试")
        return web.json_response(issued, headers={"Cache-Control": "no-store"})

    def note_visit(self, name: str, force: bool = False) -> None:
        """2.11.0-beta.7: tell other modules (jcoin's website tasks) that a player logged in or opened the site."""
        visits = self.__dict__.setdefault("_visits", {})
        now = time.time()
        if not force and now - visits.get(name.casefold(), 0) < VISIT_EVERY:
            return
        visits[name.casefold()] = now
        if len(visits) > 5000:
            for key in [k for k, at in visits.items() if now - at > VISIT_EVERY]:
                del visits[key]
        self.website_api.visited(name)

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
            "allowRegister": self.options.allow_register,
            "passwordLogin": possible,
            "loginNotice": reason,
        }
        if session is None:
            return web.json_response({**base, "loggedIn": False, "captcha": self.needs_captcha(self.client_ip(request))})
        session = await self._refresh_role(session)
        if not session.guest:
            self.note_visit(session.name)
        visible = self.visible_widgets(session)
        saved = {} if session.guest else self.store.settings(session.name)
        return web.json_response({
            **base,
            "loggedIn": True,
            "name": session.name,
            "role": session.role,
            "roleName": ROLE_NAMES[session.role],
            "guest": session.guest,
            "opServers": [{"id": s["serverId"], "name": s["displayName"]} for s in self.op_server_list(session)],
            "ownerId": not session.guest and self.is_owner_id(session.name),
            "manage": sorted(a for a in MANAGEMENT_AREAS if self.can_manage(session, a)),
            "widgets": [self.widget_info(w, session.role) for w in visible],
            "columns": COLUMNS,
            "settings": normalise_settings(saved, visible),
            "canSync": not session.guest,
            "feedbackUnread": self.feedback_unread(session),
            "birthdayToday": not session.guest and self.is_birthday(session.name),   # module_birthday
            "share": self.options.share_enabled and (not session.guest or self.options.share_guest_download),
            "customCss": (
                {"allowed": self.options.allow_css, "maxBytes": self.options.max_css_bytes,
                 "library": self.options.css_library}
                if not session.guest else {"allowed": False}
            ),
        })


class SessionRoutes:
    """/api/sessions: the account's logins on other devices; /api/owner: elevation."""

    async def owner_elevate(self, request: web.Request) -> web.StreamResponse:
        """POST {token}: an owner ID turns this session into an owner session
        with a one-time token from the backend console (``owner token get``)."""
        session = self._require(request, player=True)
        ip = self.client_ip(request)
        if not self.is_owner_id(session.name):
            raise ApiError(403, "你的游戏名不在 owner 列表里（后台命令 owner id add）")
        since = time.time() - 600
        if self.store.failures(account="owner-token:" + session.name.casefold(), since=since) >= 5:
            raise ApiError(429, "提权失败次数过多，请 10 分钟后再试")
        data = await self._json(request)
        token = str(data.get("token", "")).strip()
        if not token or len(token) > 100 or not self.store.use_owner_token(token, session.name):
            self.store.record_login(ip, "owner-token:" + session.name.casefold(), False)
            self.store.audit(session.name, session.role, "owner.elevate", ip=ip, ok=False,
                             detail={"error": "token 无效、已使用或已过期"})
            raise ApiError(400, "提权 token 无效、已被使用或已过期（有效 10 分钟，只能用一次）")
        ops = await self.op_servers(session.name)
        self.store.set_role(session, "owner", ops, True)
        self.store.audit(session.name, "owner", "owner.elevate", ip=ip)
        LOGGER.info("网页 owner 提权：%s（%s）", session.name, ip)
        return web.json_response({"ok": True})

    async def owner_drop(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        if session.elevated:
            self.store.set_role(session, self.role_from(session.ops, False), session.ops, False)
            self.store.audit(session.name, session.role, "owner.drop", ip=self.client_ip(request))
        return web.json_response({"ok": True})

    async def list_sessions(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        items = []
        for row in self.store.sessions_of(session.name):
            items.append({
                "id": row["token_hash"][:16], "current": row["token_hash"] == session.token_hash,
                "created": int(row["created"] * 1000), "lastSeen": int(row["last_seen"] * 1000),
                "expires": int(row["expires"] * 1000), "ip": row["ip"], "role": ROLE_NAMES.get(row["role"], row["role"]),
                "elevated": bool(row["elevated"]),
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
