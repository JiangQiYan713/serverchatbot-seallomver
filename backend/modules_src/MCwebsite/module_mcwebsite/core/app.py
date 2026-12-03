"""WebApp: the aiohttp application; each feature's routes are a mixin next to that feature."""
from __future__ import annotations

import asyncio
import gzip
import mimetypes
import time
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from app.network import RouteSessions

from ..audit.routes import AuditRoutes
from ..auth.access import SessionAccess
from ..auth.password import PasswordRoutes
from ..auth.routes import AuthRoutes
from ..config.options import WebsiteOptions
from ..core.store import WebStore
from ..export.queue import ExportQueue
from ..export.routes import ExportRoutes
from ..inventory.icons.download import ItemAssets
from ..inventory.routes import InventoryRoutes
from ..servers.directory import ServerDirectory
from ..settings.routes import SettingsRoutes
from ..share.routes import ShareRoutes
from ..skins.routes import SkinRoutes
from ..widgets.routes import WidgetRoutes
from .http import (
    MAX_SKIN_BYTES,
    ApiError,
    _html,
)
from .security import WebSecurity


class WebApp(WebSecurity, SessionAccess, ServerDirectory, AuthRoutes, PasswordRoutes, WidgetRoutes,
             SettingsRoutes, SkinRoutes, InventoryRoutes, ExportRoutes, ShareRoutes, AuditRoutes):
    def __init__(
        self,
        options: WebsiteOptions,
        store: WebStore,
        web_root: Path,
        assets_factory: Callable[[], ItemAssets],
        minecraft: Callable[[], Any | None],
        http: RouteSessions,
        cert_info: Callable[[], dict[str, Any]],
        version: str,
    ):
        self.options = options
        self.store = store
        self.web_root = web_root
        self.assets_factory = assets_factory
        self.asset_sets: dict[str, ItemAssets] = {}  # one per (version, resource pack)
        self._tasks: set[asyncio.Task[Any]] = set()
        self.minecraft = minecraft
        self.http = http
        self.cert_info = cert_info
        self.version = version
        self.started = time.time()
        self._overview: dict[str, tuple[float, dict[str, Any]]] = {}
        self._login_lock = asyncio.Lock()
        data_dir = web_root.parent
        self.share_root = web_root / "share"
        self.exports = ExportQueue(self, data_dir / "exports")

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
        app.router.add_post("/api/password", self.change_own_password)
        app.router.add_post("/api/admin/password", self.change_password_as_admin)
        app.router.add_get("/api/audit", self.list_audit)
        app.router.add_delete("/api/audit", self.delete_audit)
        app.router.add_get("/api/exports", self.list_exports)
        app.router.add_post("/api/exports", self.create_export)
        app.router.add_get("/api/exports/{id}/download", self.download_export)
        app.router.add_delete("/api/exports/{id}", self.delete_export)
        app.router.add_get("/api/share", self.list_share)
        app.router.add_post("/api/share/files", self.upload_share)
        app.router.add_get(r"/api/share/files/{id:\d+}/download", self.download_share)
        app.router.add_patch(r"/api/share/files/{id:\d+}", self.edit_share)
        app.router.add_delete(r"/api/share/files/{id:\d+}", self.delete_share)
        app.router.add_post("/api/share/tags", self.create_share_tag)
        app.router.add_delete(r"/api/share/tags/{id:\d+}", self.delete_share_tag)
        app.router.add_get("/assets/{path:.+}", self.static_asset)
        return app

    async def static_asset(self, request: web.Request) -> web.StreamResponse:
        """web/assets/… . Large files that rarely change ship pre-compressed
        as <name>.gz and are sent compressed (Content-Encoding: gzip), or
        unpacked on the fly for the rare client that refuses gzip."""
        root = (self.web_root / "assets").resolve()
        relative = request.match_info["path"]
        path = (root / relative).resolve()
        if root not in path.parents or path.name.startswith("."):
            raise web.HTTPNotFound()
        if path.is_file():
            return web.FileResponse(path, headers={"Cache-Control": "no-cache"})
        packed = path.with_name(path.name + ".gz")
        if not packed.is_file():
            raise web.HTTPNotFound()
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if "gzip" in request.headers.get("Accept-Encoding", ""):
            return web.Response(body=packed.read_bytes(), content_type=content_type, headers={
                "Content-Encoding": "gzip", "Cache-Control": "public, max-age=86400", "Vary": "Accept-Encoding"})
        return web.Response(body=gzip.decompress(packed.read_bytes()), content_type=content_type,
                            headers={"Cache-Control": "public, max-age=86400", "Vary": "Accept-Encoding"})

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
