"""The HTTPS site: login, widgets, settings sync, custom CSS, skins."""
from __future__ import annotations

import asyncio
import base64
import io
import ipaddress
import json
import logging
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from aiohttp import web

from app.network import RouteSessions, read_limited

from .options import REQUIRED_PLUGINS, WebsiteOptions
from .store import Session, WebStore
from .widgets import BY_ID, allowed, available, merge_saved, normalise_settings

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite")
COOKIE = "mcweb_session"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "mcweb"
PLAYER_NAME = re.compile(r"[A-Za-z0-9_.]{1,32}")
TRUSTED_SKIN = re.compile(r"https?://textures\.minecraft\.net/texture/[0-9a-fA-F]{32,128}")
ROLE_REFRESH_SECONDS = 300
OVERVIEW_TTL_SECONDS = 5
SKIN_TTL_SECONDS = 3600
GUEST_SESSIONS_PER_HOUR = 30
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
ROLE_NAMES = {"guest": "游客", "player": "玩家", "op": "OP", "owner": "Owner"}

Handler = Callable[[web.Request], Awaitable[web.StreamResponse]]


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class WebApp:
    def __init__(
        self,
        options: WebsiteOptions,
        store: WebStore,
        web_root: Path,
        skin_dir: Path,
        minecraft: Callable[[], Any | None],
        http: RouteSessions,
        cert_info: Callable[[], dict[str, Any]],
        version: str,
    ):
        self.options = options
        self.store = store
        self.web_root = web_root
        self.skin_dir = skin_dir
        self.minecraft = minecraft
        self.http = http
        self.cert_info = cert_info
        self.version = version
        self.started = time.time()
        self._overview: tuple[float, str, dict[str, Any]] | None = None
        self._login_lock = asyncio.Lock()

    # ------------------------------------------------------------------ app

    def build(self) -> web.Application:
        app = web.Application(
            middlewares=[self._security_middleware], client_max_size=self.options.max_css_bytes + 16_384
        )
        app.router.add_get("/", self.index)
        app.router.add_post("/api/login", self.login)
        app.router.add_post("/api/guest", self.guest)
        app.router.add_post("/api/logout", self.logout)
        app.router.add_get("/api/me", self.me)
        app.router.add_get("/api/widget/{id}", self.widget)
        app.router.add_put("/api/settings", self.save_settings)
        app.router.add_get("/api/css", self.get_css)
        app.router.add_put("/api/css", self.put_css)
        app.router.add_delete("/api/css", self.delete_css)
        app.router.add_get("/api/skin.png", self.skin)
        app.router.add_static("/assets/", self.web_root / "assets", follow_symlinks=False)
        return app

    @web.middleware
    async def _security_middleware(self, request: web.Request, handler: Handler) -> web.StreamResponse:
        try:
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                self._check_csrf(request)
            response = await handler(request)
        except ApiError as error:
            response = web.json_response({"error": error.message}, status=error.status)
        except web.HTTPException as error:
            response = error
        headers = response.headers
        headers.setdefault("Content-Security-Policy", CSP)
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        return response

    def _check_csrf(self, request: web.Request) -> None:
        # Cross-site forms cannot set custom headers, and the cookie is
        # SameSite=Strict; the Origin check covers older browsers.
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            raise ApiError(403, "请求来源无效")
        origin = request.headers.get("Origin")
        if origin is None:
            return
        allowed_origins = {f"https://{request.host}"}
        if self.options.public_origin:
            allowed_origins.add(self.options.public_origin)
        if origin not in allowed_origins:
            raise ApiError(403, "请求来源无效")

    def client_ip(self, request: web.Request) -> str:
        remote = request.remote or ""
        try:
            address = ipaddress.ip_address(remote)
        except ValueError:
            return remote
        if any(address in network for network in self.options.trusted_proxies):
            forwarded = request.headers.get("CF-Connecting-IP") or (
                request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            )
            try:
                return str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
        return remote

    # ------------------------------------------------------------ sessions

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

    # -------------------------------------------------------- minecraft side

    def _servers(self) -> list[dict[str, Any]]:
        api = self.minecraft()
        return api.servers() if api is not None else []

    def auth_server(self) -> dict[str, Any] | None:
        servers = self._servers()
        if self.options.server_id:
            return next((s for s in servers if s["serverId"] == self.options.server_id), None)
        with_authme = [s for s in servers if s["integrations"].get("AuthMe")]
        return with_authme[0] if with_authme else (servers[0] if servers else None)

    def login_state(self) -> tuple[bool, str]:
        """(password login possible, reason shown when it is not)."""
        api = self.minecraft()
        if api is None:
            return False, "后台没有加载 module_MCserver，暂时只能以游客身份进入。"
        server = self.auth_server()
        if server is None:
            wanted = f"服务器 {self.options.server_id}" if self.options.server_id else "MC 服务器"
            return False, f"{wanted}当前没有连接到后台，暂时只能以游客身份进入。"
        if "module_request" not in server["features"]:
            return False, f"{server['displayName']} 的插件版本过旧（需要 1.1.0+），暂时只能以游客身份进入。"
        missing = [name for name in REQUIRED_PLUGINS if not server["integrations"].get(name)]
        if missing:
            return False, f"{server['displayName']} 缺少必选插件 {'、'.join(missing)}，暂时只能以游客身份进入。"
        return True, ""

    async def _request(self, server_id: str, action: str, data: dict[str, Any]) -> dict[str, Any]:
        api = self.minecraft()
        if api is None:
            raise ApiError(503, "后台没有加载 module_MCserver")
        try:
            return await api.request(server_id, action, data, timeout=10)
        except api.RequestError as error:
            raise ApiError(503, str(error)) from error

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

    # ---------------------------------------------------------------- pages

    async def index(self, request: web.Request) -> web.StreamResponse:
        path = self.web_root / "index.html"
        text = path.read_text(encoding="utf-8").replace("{{TITLE}}", _html(self.options.title))
        return web.Response(text=text, content_type="text/html", headers={"Cache-Control": "no-cache"})

    # ---------------------------------------------------------------- login

    async def _json(self, request: web.Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except (ValueError, UnicodeDecodeError) as error:
            raise ApiError(400, "请求格式错误") from error
        if not isinstance(data, dict):
            raise ApiError(400, "请求格式错误")
        return data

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

    # ------------------------------------------------------------------- me

    def _integrations(self) -> dict[str, Any]:
        server = self.auth_server()
        return server["integrations"] if server else {}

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
        visible = available(session.role, self._integrations(), self.options.dynmap_url)
        saved = {} if session.guest else self.store.settings(session.name)
        return web.json_response({
            **base,
            "loggedIn": True,
            "name": session.name,
            "role": session.role,
            "roleName": ROLE_NAMES[session.role],
            "guest": session.guest,
            "widgets": [
                {"id": w.id, "title": w.title, "tier": w.tier, "description": w.description}
                for w in visible
            ],
            "settings": normalise_settings(saved, visible),
            "canSync": not session.guest,
            "customCss": (
                {"allowed": self.options.allow_css, "maxBytes": self.options.max_css_bytes,
                 "active": bool(self.store.css(session.name))}
                if not session.guest else {"allowed": False}
            ),
        })

    # -------------------------------------------------------------- widgets

    async def widget(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request))
        widget = BY_ID.get(request.match_info["id"])
        # Unknown and forbidden widgets look the same to the browser.
        if widget is None or not allowed(widget, session.role):
            raise ApiError(404, "没有这个组件")
        if widget.requires and not self._integrations().get(widget.requires):
            raise ApiError(404, "没有这个组件")
        handler = getattr(self, f"_widget_{widget.id}")
        return web.json_response(await handler(session))

    async def _overview_data(self) -> tuple[str, dict[str, Any]] | None:
        server = self.auth_server()
        if server is None or "module_request" not in server["features"]:
            return None
        cached = self._overview
        if cached and cached[1] == server["serverId"] and time.time() - cached[0] < OVERVIEW_TTL_SECONDS:
            return server["displayName"], cached[2]
        data = await self._request(server["serverId"], "web.overview", {})
        self._overview = (time.time(), server["serverId"], data)
        return server["displayName"], data

    async def _widget_server(self, session: Session) -> dict[str, Any]:
        servers = [{"name": s["displayName"], "online": True} for s in self._servers()]
        overview = await self._overview_data()
        result: dict[str, Any] = {"servers": servers}
        if overview is not None:
            name, data = overview
            result.update({
                "server": name,
                "onlineCount": data.get("onlineCount", 0),
                "maxPlayers": data.get("maxPlayers", 0),
                "version": data.get("minecraftVersion", ""),
            })
        return result

    async def _widget_account(self, session: Session) -> dict[str, Any]:
        server = self.auth_server()
        if server is None:
            raise ApiError(503, "MC 服务器当前没有连接")
        placeholders = dict(self.options.placeholders)
        for plugin, values in self.options.integration_placeholders.items():
            if server["integrations"].get(plugin):
                placeholders.update(values)
        info = await self._request(
            server["serverId"], "web.player", {"player": session.name, "placeholders": placeholders}
        )
        api = self.minecraft()
        matrix_id = api.binding_for_player(server["serverId"], session.name) if api else None
        return {
            "server": server["displayName"],
            "name": info.get("name", session.name),
            "uuid": info.get("uuid", session.uuid),
            "online": bool(info.get("online")),
            "op": bool(info.get("op")),
            "role": ROLE_NAMES[session.role],
            "world": info.get("world"),
            "firstPlayed": info.get("firstPlayed"),
            "lastPlayed": info.get("lastPlayed"),
            "matrixId": matrix_id,
            "placeholders": info.get("placeholders") or {},
        }

    async def _widget_skin(self, session: Session) -> dict[str, Any]:
        return {"name": session.name, "url": "/api/skin.png"}

    async def _widget_map(self, session: Session) -> dict[str, Any]:
        return {"url": self.options.dynmap_url}

    async def _widget_online(self, session: Session) -> dict[str, Any]:
        overview = await self._overview_data()
        if overview is None:
            raise ApiError(503, "MC 服务器当前没有连接")
        name, data = overview
        return {"server": name, **data}

    async def _widget_plugins(self, session: Session) -> dict[str, Any]:
        return {"servers": [
            {"name": s["displayName"], "serverId": s["serverId"], "plugin": s["pluginVersion"],
             "platform": s["platform"], "integrations": s["integrations"],
             "required": list(REQUIRED_PLUGINS)}
            for s in self._servers()
        ]}

    async def _widget_site(self, session: Session) -> dict[str, Any]:
        return {
            "version": self.version,
            "uptimeSeconds": int(time.time() - self.started),
            "sessions": self.store.session_counts(),
            "recentLogins": [
                {**item, "at": datetime.fromtimestamp(item["at"], timezone.utc).isoformat()}
                for item in self.store.recent_logins(10)
            ],
            "https": self.cert_info(),
        }

    # ------------------------------------------------------------- settings

    async def save_settings(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        data = await self._json(request)
        visible = available(session.role, self._integrations(), self.options.dynmap_url)
        cleaned = normalise_settings(data, visible)
        self.store.save_settings(session.name, merge_saved(self.store.settings(session.name), cleaned))
        return web.json_response({"ok": True, "settings": cleaned})

    async def get_css(self, request: web.Request) -> web.StreamResponse:
        session = self._session(request)
        css = self.store.css(session.name) if session and not session.guest and self.options.allow_css else ""
        return web.Response(text=css, content_type="text/css", headers={"Cache-Control": "no-store"})

    async def put_css(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        if not self.options.allow_css:
            raise ApiError(403, "本站未开放自定义 CSS")
        body = await request.read()
        if len(body) > self.options.max_css_bytes:
            raise ApiError(413, f"CSS 不能超过 {self.options.max_css_bytes // 1024} KB")
        try:
            css = body.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ApiError(400, "CSS 必须是 UTF-8 文本") from error
        # The stylesheet is served as text/css under a strict CSP; this only
        # stops it from closing a <style> element if someone ever inlines it.
        if "</" in css.replace("<\\/", ""):
            raise ApiError(400, "CSS 中不能包含 </")
        self.store.save_css(session.name, css)
        return web.json_response({"ok": True})

    async def delete_css(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self.store.save_css(session.name, "")
        return web.json_response({"ok": True})

    # ----------------------------------------------------------------- skin

    async def skin(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        cache = self.skin_dir / f"{session.name.casefold()}.png"
        try:
            fresh = time.time() - cache.stat().st_mtime < SKIN_TTL_SECONDS
        except OSError:
            fresh = False
        if not fresh:
            data = await self._fetch_skin(session.name)
            if data is not None:
                self.skin_dir.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(data)
        if not cache.is_file():
            raise ApiError(404, "找不到皮肤")
        return web.Response(
            body=cache.read_bytes(), content_type="image/png",
            headers={"Cache-Control": "private, max-age=600"},
        )

    async def _fetch_skin(self, name: str) -> bytes | None:
        url = None
        server = self.auth_server()
        if server is not None and "module_request" in server["features"]:
            try:
                info = await self._request(server["serverId"], "web.player", {"player": name})
                texture = info.get("skinTexture")
                if isinstance(texture, str) and TRUSTED_SKIN.fullmatch(texture):
                    url = texture
            except ApiError:
                pass
        try:
            if url is None:
                url = await self._mojang_skin_url(name)
            if url is None:
                return None
            return await self._download_png(url)
        except Exception as error:  # network trouble: keep any cached copy
            LOGGER.info("获取 %s 的皮肤失败：%s", name, error)
            return None

    async def _mojang_skin_url(self, name: str) -> str | None:
        async def fetch(session: Any) -> str | None:
            async with session.get(f"https://api.mojang.com/users/profiles/minecraft/{name}") as response:
                if response.status != 200:
                    return None
                profile = json.loads(await read_limited(response, 65_536) or b"{}")
            player_id = str(profile.get("id", ""))
            if not re.fullmatch(r"[0-9a-fA-F]{32}", player_id):
                return None
            async with session.get(
                f"https://sessionserver.mojang.com/session/minecraft/profile/{player_id}"
            ) as response:
                if response.status != 200:
                    return None
                data = json.loads(await read_limited(response, 65_536) or b"{}")
            for prop in data.get("properties") or []:
                if prop.get("name") == "textures":
                    decoded = json.loads(base64.b64decode(prop.get("value", "")))
                    skin = ((decoded.get("textures") or {}).get("SKIN") or {}).get("url", "")
                    return skin if TRUSTED_SKIN.fullmatch(skin) else None
            return None

        return await self.http.request(fetch)

    async def _download_png(self, url: str) -> bytes | None:
        async def fetch(session: Any) -> bytes | None:
            async with session.get(url) as response:
                if response.status != 200:
                    return None
                return await read_limited(response, 65_536)

        data = await self.http.request(fetch)
        if data is None:
            return None
        from PIL import Image

        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "PNG" or image.size not in {(64, 64), (64, 32)}:
                    return None
        except Exception:
            return None
        return data


def _html(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )

