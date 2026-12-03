"""WebApp: the aiohttp application; each feature's routes are a mixin next to that feature."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from app.network import RouteSessions

from ..auth.access import SessionAccess
from ..auth.routes import AuthRoutes
from ..config.options import WebsiteOptions
from ..core.store import WebStore
from ..inventory.icons.download import ItemAssets
from ..inventory.routes import InventoryRoutes
from ..servers.directory import ServerDirectory
from ..settings.routes import SettingsRoutes
from ..skins.routes import SkinRoutes
from ..widgets.routes import WidgetRoutes
from .http import (
    MAX_SKIN_BYTES,
    ApiError,
    _html,
)
from .security import WebSecurity


class WebApp(WebSecurity, SessionAccess, ServerDirectory, AuthRoutes, WidgetRoutes, SettingsRoutes, SkinRoutes, InventoryRoutes):
    def __init__(
        self,
        options: WebsiteOptions,
        store: WebStore,
        web_root: Path,
        assets: ItemAssets,
        minecraft: Callable[[], Any | None],
        http: RouteSessions,
        cert_info: Callable[[], dict[str, Any]],
        version: str,
    ):
        self.options = options
        self.store = store
        self.web_root = web_root
        self.assets = assets
        self._tasks: set[asyncio.Task[Any]] = set()
        self.minecraft = minecraft
        self.http = http
        self.cert_info = cert_info
        self.version = version
        self.started = time.time()
        self._overview: tuple[float, str, dict[str, Any]] | None = None
        self._login_lock = asyncio.Lock()

    def build(self) -> web.Application:
        app = web.Application(
            middlewares=[self._security_middleware],
            client_max_size=max(self.options.max_css_bytes, MAX_SKIN_BYTES) + 16_384,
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
        app.router.add_get("/api/skins", self.list_skins)
        app.router.add_post("/api/skins", self.upload_skin)
        app.router.add_get(r"/api/skins/{id:\d+}.png", self.skin_file)
        app.router.add_patch(r"/api/skins/{id:\d+}", self.edit_skin)
        app.router.add_delete(r"/api/skins/{id:\d+}", self.remove_skin)
        app.router.add_post(r"/api/skins/{id:\d+}/activate", self.activate_skin)
        app.router.add_get("/api/inventory", self.inventory)
        app.router.add_get("/api/icon", self.icon)
        app.router.add_static("/assets/", self.web_root / "assets", follow_symlinks=False)
        return app

    async def index(self, request: web.Request) -> web.StreamResponse:
        path = self.web_root / "index.html"
        text = path.read_text(encoding="utf-8").replace("{{TITLE}}", _html(self.options.title))
        return web.Response(text=text, content_type="text/html", headers={"Cache-Control": "no-cache"})

    async def _json(self, request: web.Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except (ValueError, UnicodeDecodeError) as error:
            raise ApiError(400, "请求格式错误") from error
        if not isinstance(data, dict):
            raise ApiError(400, "请求格式错误")
        return data
