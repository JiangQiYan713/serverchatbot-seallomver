"""WebApp: the aiohttp application; each feature's routes are a mixin next to that feature."""
from __future__ import annotations

import asyncio
import gzip
import mimetypes
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from app.network import RouteSessions

from ..audit.routes import AuditRoutes
from ..auth.access import SessionAccess
from ..auth.password import PasswordRoutes
from ..auth.register import RegisterRoutes
from ..birthdays.routes import BirthdayRoutes
from ..auth.routes import AuthRoutes, SessionRoutes
from ..config.options import WebsiteOptions
from ..core.store import WebStore
from ..css.routes import CssRoutes
from ..export.queue import ExportQueue
from ..ext.registry import WebsiteAPI
from ..ext.routes import ExtensionRoutes
from ..export.routes import ExportRoutes
from ..feedback.routes import FeedbackRoutes
from ..heads.routes import HeadRoutes
from ..i18n.routes import LanguageRoutes
from ..https.routes import HttpsRoutes
from ..inventory.icons.download import ItemAssets
from ..inventory.routes import InventoryRoutes
from ..leaderboards.combo import ComboRoutes
from ..links.routes import LinkRoutes
from ..leaderboards.routes import LeaderboardRoutes
from ..perf.routes import PerfRoutes
from ..map.routes import MapRoutes
from ..plugins.latest import LatestVersions
from ..plugins.routes import PluginRoutes
from ..servers.addresses import AddressRoutes
from ..servers.directory import ServerDirectory
from ..settings.routes import SettingsRoutes
from ..share.routes import ShareRoutes
from ..skins.library import ServerSkinRoutes
from ..skins.routes import SkinRoutes
from ..widgets.routes import WidgetRoutes
from .http import (
    MAX_SKIN_BYTES,
    ApiError,
    _html,
)
from .security import WebSecurity


class WebApp(WebSecurity, SessionAccess, ServerDirectory, AuthRoutes, SessionRoutes, PasswordRoutes, RegisterRoutes, HeadRoutes,
             LanguageRoutes,
             WidgetRoutes, SettingsRoutes, CssRoutes, SkinRoutes, ServerSkinRoutes, InventoryRoutes,
             ExportRoutes, ShareRoutes, AuditRoutes, PluginRoutes, MapRoutes, FeedbackRoutes, HttpsRoutes,
             LeaderboardRoutes, ComboRoutes, PerfRoutes, LinkRoutes, BirthdayRoutes, ExtensionRoutes,
             AddressRoutes):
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
        website_api: WebsiteAPI | None = None,
    ):
        self.options = options
        self.website_api = website_api or WebsiteAPI()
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
        self._plugin_reports: dict[str, tuple[float, dict[str, Any]]] = {}
        self._pack_lists: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._ready_sets: dict[str, str] = {}   # server id → key of the last icon set that was ready
        self._map_keys: dict[str, str] = {}
        self._map_http: Any = None
        self._issues: dict[str, Any] = {}
        self._issue_task: asyncio.Task[Any] | None = None
        self._texture_cache: OrderedDict[str, bytes] = OrderedDict()
        self._import_task: asyncio.Task[Any] | None = None
        self._leaderboard_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self.latest_versions = LatestVersions(http, data_dir / "cache" / "plugin-versions.json",
                                              options.plugins_cache_seconds, options.feedback_repository)

    def build(self) -> web.Application:
        app = web.Application(
            middlewares=[self._security_middleware],
            client_max_size=max(self.options.max_css_bytes, MAX_SKIN_BYTES) + 16_384,
        )
        app.router.add_get("/", self.index)
        app.router.add_post("/api/login", self.login)
        app.router.add_get("/api/captcha", self.captcha)
        app.router.add_post("/api/guest", self.guest)
        app.router.add_get("/api/register", self.register_info)
        app.router.add_post("/api/register", self.register)
        app.router.add_post("/api/logout", self.logout)
        app.router.add_get("/api/me", self.me)
        app.router.add_get("/api/widget/{id}", self.widget)
        app.router.add_put("/api/settings", self.save_settings)
        app.router.add_put("/api/prefs", self.save_pref)
        app.router.add_get("/api/sessions", self.list_sessions)
        app.router.add_delete("/api/sessions/{id}", self.revoke_session)
        app.router.add_post("/api/owner/elevate", self.owner_elevate)
        app.router.add_post("/api/owner/drop", self.owner_drop)
        app.router.add_get("/api/head/{name}", self.player_head)
        app.router.add_get("/api/logins", self.list_logins)
        app.router.add_get("/api/lang", self.list_languages)
        app.router.add_get(r"/api/lang/{code}.json", self.language_file)
        app.router.add_get("/api/css", self.get_css)
        app.router.add_get("/api/css/slots", self.css_slots)
        app.router.add_post(r"/api/css/slots/{slot:\d}/source", self.css_slot_source)
        app.router.add_get("/api/css/example.css", self.css_example)
        app.router.add_put(r"/api/css/slots/{slot:\d}", self.save_css_slot)
        app.router.add_delete(r"/api/css/slots/{slot:\d}", self.clear_css_slot)
        app.router.add_post(r"/api/css/slots/{slot:\d}/enable", self.enable_css_slot)
        app.router.add_post(r"/api/css/slots/{slot:\d}/load", self.load_css_slot)
        app.router.add_post(r"/api/css/slots/{slot:\d}/publish", self.publish_css_slot)
        app.router.add_put("/api/css/gap", self.save_css_gap)
        app.router.add_get("/api/css/library", self.list_css_library)
        app.router.add_get(r"/api/css/builtin/{key:[a-z]+}.css", self.css_builtin_file)
        app.router.add_get(r"/api/css/library/{id:\d+}.css", self.css_library_file)
        app.router.add_patch(r"/api/css/library/{id:\d+}", self.edit_css_entry)
        app.router.add_delete(r"/api/css/library/{id:\d+}", self.delete_css_entry)
        app.router.add_post(r"/api/css/library/{id:\d+}/review", self.review_css_entry)
        app.router.add_get(r"/api/css/library/{id:\d+}/info", self.css_entry_info)
        app.router.add_put(r"/api/css/library/{id:\d+}/content", self.update_css_entry)
        app.router.add_post("/api/css/check", self.check_css_text)
        app.router.add_get("/api/skin-library", self.list_library)
        app.router.add_post("/api/skin-library", self.upload_library)
        app.router.add_post("/api/skin-library/from-copy", self.library_from_copy)
        app.router.add_post("/api/skin-library/import", self.start_library_import)
        app.router.add_get(r"/api/skin-library/{id:\d+}.png", self.library_file)
        app.router.add_post(r"/api/skin-library/{id:\d+}/save", self.save_library)
        app.router.add_post(r"/api/skin-library/{id:\d+}/delete", self.delete_library)
        app.router.add_post(r"/api/skin-library/{id:\d+}/reject", self.reject_library_request)
        app.router.add_post("/api/plugins/check", self.check_plugins)
        app.router.add_get("/api/admin/https", self.get_https)
        app.router.add_put("/api/admin/https", self.put_https)
        app.router.add_post("/api/feedback/seen", self.feedback_seen)
        app.router.add_get("/api/feedback/modules", self.feedback_modules)
        app.router.add_get("/api/feedback/plugins", self.feedback_plugins)
        app.router.add_get("/api/leaderboards", self.leaderboards)
        app.router.add_get("/api/leaderboards/web", self.web_leaderboards)
        app.router.add_get("/api/leaderboards/parkour", self.parkour_leaderboards)
        app.router.add_get("/api/leaderboards/page", self.leaderboard_page)
        app.router.add_put("/api/leaderboards/names", self.rename_leaderboard)
        app.router.add_put("/api/leaderboards/follow", self.follow_leaderboards)
        app.router.add_get("/api/leaderboards/combo", self.combo_list)
        app.router.add_post("/api/leaderboards/combo", self.combo_create)
        app.router.add_post("/api/leaderboards/combo/check", self.combo_check)
        app.router.add_put(r"/api/leaderboards/combo/{id:\d+}", self.combo_update)
        app.router.add_delete(r"/api/leaderboards/combo/{id:\d+}", self.combo_delete)
        app.router.add_get("/api/perf", self.perf_history)
        app.router.add_put("/api/birthday", self.set_birthday)
        app.router.add_delete("/api/birthday", self.delete_birthday)
        app.router.add_put("/api/admin/birthdays", self.admin_set_birthday)
        app.router.add_delete("/api/admin/birthdays", self.admin_delete_birthday)
        app.router.add_post("/api/admin/birthday-gifts", self.save_birthday_gift)
        app.router.add_put(r"/api/admin/birthday-gifts/{id:\d+}", self.save_birthday_gift)
        app.router.add_delete(r"/api/admin/birthday-gifts/{id:\d+}", self.delete_birthday_gift)
        app.router.add_post(r"/api/admin/birthday-gifts/{id:\d+}/test", self.test_birthday_gift)
        app.router.add_get("/api/map/residences", self.map_residences)
        app.router.add_route("GET", "/map/{key}/{server}/{path:.*}", self.map_proxy)
        app.router.add_route("OPTIONS", "/map/{key}/{server}/{path:.*}", self.map_preflight)
        app.router.add_put("/api/servers/address", self.put_server_address)   # 2.11.0-beta.7
        app.router.add_post("/api/links", self.links_create)
        app.router.add_put(r"/api/links/{id:\d+}", self.links_update)
        app.router.add_delete(r"/api/links/{id:\d+}", self.links_delete)
        app.router.add_route("*", "/lan/{key}/{slug}", self.lan_redirect)
        app.router.add_route("*", "/lan/{key}/{slug}/{path:.*}", self.lan_proxy)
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
        app.router.add_post("/api/exports/inspect", self.inspect_export)
        app.router.add_get("/api/exports/{id}/download", self.download_export)
        app.router.add_delete("/api/exports/{id}", self.delete_export)
        app.router.add_get("/api/share", self.list_share)
        app.router.add_post("/api/share/files", self.upload_share)
        app.router.add_get(r"/api/share/files/{id:\d+}/download", self.download_share)
        app.router.add_post(r"/api/share/files/{id:\d+}/buy", self.buy_share)
        app.router.add_put("/api/share/settings", self.save_share_settings)
        app.router.add_patch(r"/api/share/files/{id:\d+}", self.edit_share)
        app.router.add_delete(r"/api/share/files/{id:\d+}", self.delete_share)
        app.router.add_post("/api/share/tags", self.create_share_tag)
        app.router.add_delete(r"/api/share/tags/{id:\d+}", self.delete_share_tag)
        app.router.add_patch(r"/api/share/tags/{id:\d+}", self.rename_share_tag)
        app.router.add_post(r"/api/share/files/{id:\d+}/pin", self.pin_share)
        app.router.add_route("*", r"/api/ext/{name:[a-z][a-z0-9_]{1,15}}/{path:.*}", self.extension_api)
        app.router.add_get(r"/ext/{name:[a-z][a-z0-9_]{1,15}}/{path:.+}", self.extension_file)
        app.router.add_get(r"/pub/{name:[a-z][a-z0-9_]{1,15}}/{path:.+}", self.public_file)
        app.router.add_get("/assets/{path:.+}", self.static_asset)
        return app

    async def close(self) -> None:
        if self._import_task is not None:
            self._import_task.cancel()
        if self._map_http is not None and not self._map_http.closed:
            await self._map_http.close()
        await self.close_lan()
        for task in list(self._tasks):
            task.cancel()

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
