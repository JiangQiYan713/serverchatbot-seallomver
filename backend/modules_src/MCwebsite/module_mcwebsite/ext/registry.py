"""The "website" service: other modules add widgets, API routes and static files.

A module that wants to add to the page (module_jcoin does) registers an
extension object while it runs::

    website = context.service("website")
    website.register(extension)          # again whenever website changed (module reload)
    website.unregister(extension)        # in stop()

The extension is any object with:

``name``
    ``[a-z][a-z0-9_]{1,15}``; its API is ``/api/ext/<name>/…`` and its files ``/ext/<name>/…``.
``widgets``
    list of dicts ``{id, title, tier, description, min_w, min_h, w, h, dependencies, extras}``
    (``extras``: "op" / "owner" when the widget has management parts for that role, for its tag);
    ``id`` must be ``<name>`` or start with ``<name>_`` (``<name>`` alone: 2.12.0-beta.1); ``tier`` is
    guest / player / op / owner; ``area`` (optional): only those who may manage that area see it;
    ``dependencies`` is ``{modules: [...], plugins: [...], optional: [...]}``.
``static_dir``
    folder served at ``/ext/<name>/`` (no listing, no dot files).
``script``
    file in ``static_dir``: an ES module exporting ``RENDERERS = {widget id: render(data, {reload})}``;
    it may import ``/assets/js/core.js`` and ``/assets/js/codeedit.js``.
``async widget(widget_id, viewer) -> dict``
    data for one widget (viewer: :class:`Viewer`).
``async handle(method, path, viewer, data, query) -> dict | website.File``
    ``/api/ext/<name>/<path>``; ``data`` is the JSON body (or {}); raise
    ``website.Error(status, message)`` for an error answer. A request whose
    Content-Type is not JSON (a file upload, at most ``upload_max_bytes`` of
    the extension) gets ``{"_body": bytes, "_type": content type, "_name":
    X-File-Name header}``. Return ``website.File(body, content_type)`` to send
    a file / image instead of JSON (2.1.0+).
``async account_rows(viewer) -> list[(label, value)]`` (optional)
    extra lines for the 账号信息 widget.
``async leaderboards(viewer) -> list[dict]`` (optional, 2.8.0+)
    web rankings for the 排行榜 widget's “网页排行”: ``{board, label, description, rows}``, rows
    already sorted ``{position, name, score, value, excluded}`` (excluded: listed, not ranked, e.g.
    admins with score -1 and value "不参与"). The widget shows the top, the viewer's row and pages of 10.
``visible(widget_id, role) -> bool`` (optional)
    hides a widget (e.g. a feature turned off).
``upload_dir`` (optional, 2.11.0-beta.12)
    a folder: uploads are streamed into a temporary file there instead of memory and ``handle`` gets
    ``{"_path": Path, "_size": bytes, "_type", "_name"}``; move the file away to keep it (it is deleted
    after ``handle`` returns otherwise). ``upload_max_bytes`` still limits the size.
``routes`` (optional, 2.12.0-beta.1)
    list of ``(method, path regex, handler)`` for paths of their own outside ``/api/ext/`` (features that
    moved out of module_MCwebsite keep their URLs: ``/api/perf``, ``/lan/…``). Only ``/api/…`` and
    ``/lan/…`` paths no built-in route answers reach them; ``method`` "*" = any. ``async handler(request,
    call) -> dict | aiohttp response`` with ``call`` a :class:`RouteCall`. CSRF is checked like any
    other request (not under /lan/); errors: raise ``website.Error``.
``async public(path, ip) -> website.PublicFile | None`` (optional, 2.11.0-beta.12)
    ``/pub/<name>/<path>`` **without login** (e.g. resource pack downloads for the Minecraft client);
    None = 404. Only for things meant to be public.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..core.http import LOGGER, ApiError
from ..core.records import rank

NAME = re.compile(r"[a-z][a-z0-9_]{1,15}")
TIERS = ("guest", "player", "op", "owner")
VISIT_EVERY = 600     # seconds: a player opening the website again within this is not a new visit


def _log_failure(task: "asyncio.Future[Any]") -> None:
    if not task.cancelled() and task.exception() is not None:
        LOGGER.error("网页访问事件的处理出错", exc_info=task.exception())


# 2.12.0-beta.1: widget ids of features that moved into modules, kept so saved page layouts stay valid
MOVED_WIDGET_IDS = {"birthday": ("birthdays",)}


@dataclass(frozen=True, slots=True)

class File:
    """An extension's non-JSON answer: an image, a download."""

    body: bytes
    content_type: str
    filename: str = ""          # set: a download (Content-Disposition: attachment)
    cache_seconds: int = 0      # private cache time


@dataclass(frozen=True, slots=True)
class PublicFile:
    """2.11.0-beta.12: a file on disk for ``/pub/<name>/…`` (streamed, Range requests work)."""

    path: Path
    content_type: str = "application/octet-stream"
    filename: str = ""          # set: Content-Disposition attachment
    cache_seconds: int = 0      # public cache time (use only for URLs whose content never changes)


class RouteCall:
    """What a route handler of an extension gets (2.12.0-beta.1)."""

    def __init__(self, app: Any, request: Any, match: re.Match[str]):
        self._app = app
        self.request = request
        self.match = match
        self.ip = app.client_ip(request)
        self._session: Any = None

    async def viewer(self, *, player: bool = False) -> Viewer:
        """The signed-in visitor (401 when not signed in; ``player``: guests get 403 too)."""
        self._session = await self._app._refresh_role(self._app._require(self.request, player=player))
        return self._app._viewer(self._session, self.request)

    def optional_viewer(self) -> Viewer | None:
        """The visitor when signed in, else None (no error)."""
        try:
            session = self._app._require(self.request)
        except ApiError:
            return None
        self._session = session
        return self._app._viewer(session, self.request)

    async def json(self) -> dict[str, Any]:
        return await self._app._json(self.request)

    def session_key(self) -> str:
        """A key for the visitor's session that dies with it (what /map/<key>/… uses); call viewer() first."""
        if self._session is None:
            raise ApiError(401, "请先登录")
        return self._app._map_key(self._session)

    def session_by_key(self, key: str) -> Viewer | None:
        """The visitor whose session has this key (for URLs like /lan/<key>/…; guests too), else None."""
        session = self._app._session_for_map_key(key)
        return None if session is None else self._app._viewer(session, self.request)


@dataclass(frozen=True, slots=True)
class Viewer:
    """Who is asking (for an extension).

    ``role``: owner = an owner who entered an elevation token (everything);
    op = in the op-list of at least one server (``ops``); player; guest.
    Server data is managed only by OPs of that server (:meth:`server_op`);
    website-wide functions by :meth:`can` (``management.<area>`` in
    config_MCwebsite.yml: owner by default, or op)."""

    name: str
    role: str        # guest / player / op / owner
    guest: bool
    ip: str = ""
    ops: frozenset[str] = frozenset()
    manage: frozenset[str] = frozenset()
    # 2.11.0-beta.11: the site's host names as this visitor reached it (Host / the proxy's forwarded host,
    # server.public_url), lower case without port, e.g. for module_social telling look-alike links apart
    hosts: frozenset[str] = frozenset()
    # 2.12.0-beta.1: makes the per-session key (as in /map/<key>/…, /lan/<key>/…); see session_key()
    key_source: Any = field(default=None, compare=False, repr=False)

    def session_key(self) -> str:
        """A key for this visitor's session that dies with it ("" for a guest or without a session)."""
        return "" if self.guest or self.key_source is None else str(self.key_source())

    @property
    def is_op(self) -> bool:
        """OP of at least one server, or an elevated owner."""
        return rank(self.role) >= rank("op")

    @property
    def is_owner(self) -> bool:
        """An elevated owner."""
        return self.role == "owner"

    def server_op(self, server_id: str) -> bool:
        return self.is_owner or server_id in self.ops

    def can(self, area: str) -> bool:
        """May manage the website-wide function ``area`` (e.g. "jcoin")."""
        return self.is_owner or area in self.manage


class WebsiteAPI:
    """Shared with other modules as service "website"."""

    #: raise website.Error(status, message) from an extension's handle()
    Error = ApiError
    Viewer = Viewer
    File = File
    PublicFile = PublicFile

    def __init__(self) -> None:
        self._extensions: dict[str, Any] = {}
        self._audit: Callable[..., None] | None = None
        self._owners: Callable[[], frozenset[str]] = frozenset
        self._app: Any = None
        self._visit_listeners: list[Callable[[str], Any]] = []

    # ------------------------------------------------------------ visits (2.11.0-beta.7)

    def on_visit(self, listener: Callable[[str], Any]) -> None:
        """Call ``listener(player name)`` when a registered player (not a guest) logs in to the website, and
        when one opens it while logged in (at most every VISIT_EVERY seconds per player). A coroutine
        function is run as a task. jcoin uses it for tasks checked on the website (新手礼包 …)."""
        if listener not in self._visit_listeners:
            self._visit_listeners.append(listener)

    def off_visit(self, listener: Callable[[str], Any]) -> None:
        if listener in self._visit_listeners:
            self._visit_listeners.remove(listener)

    def visited(self, name: str) -> None:
        """Called by the website; a listener's error is logged, never raised."""
        for listener in list(self._visit_listeners):
            try:
                result = listener(name)
                if asyncio.iscoroutine(result):
                    task = asyncio.ensure_future(result)
                    task.add_done_callback(_log_failure)
            except Exception:  # noqa: BLE001 - another module's problem must not break the login
                LOGGER.exception("网页访问事件的处理出错")

    # ------------------------------------------------------------ extensions

    def register(self, extension: Any) -> None:
        name = str(getattr(extension, "name", ""))
        if not NAME.fullmatch(name):
            raise ValueError(f"扩展名称无效：{name!r}")
        for widget in getattr(extension, "widgets", ()):
            wid = str(widget.get("id", ""))
            moved = wid in MOVED_WIDGET_IDS.get(name, ())   # ids from before the split keep saved layouts
            if not (wid == name or wid.startswith(name + "_") or moved) or widget.get("tier") not in TIERS:
                raise ValueError(f"扩展 {name} 的组件 {widget.get('id')!r} 无效")
        self._extensions[name] = extension

    def unregister(self, extension: Any) -> None:
        name = str(getattr(extension, "name", ""))
        if self._extensions.get(name) is extension:
            del self._extensions[name]

    def registered(self, extension: Any) -> bool:
        return self._extensions.get(str(getattr(extension, "name", ""))) is extension

    def extension(self, name: str) -> Any | None:
        return self._extensions.get(name)

    def extensions(self) -> list[Any]:
        return list(self._extensions.values())

    def widget_owner(self, widget_id: str) -> tuple[Any, dict[str, Any]] | None:
        for extension in self._extensions.values():
            for widget in getattr(extension, "widgets", ()):
                if widget.get("id") == widget_id:
                    return extension, widget
        return None

    # ------------------------------------------------------------ helpers for extensions

    def audit(self, viewer: Viewer, action: str, *, target: str = "", detail: dict[str, Any] | None = None,
              server: str = "") -> None:
        """Adds a line to the website's sensitive-operation log (敏感操作记录)."""
        if self._audit is not None:
            extra = {"server": server} if server else {}
            self._audit(viewer.name, viewer.role, action, target=target, ip=viewer.ip, detail=detail or {}, **extra)

    async def icon_set(self, server_id: str) -> dict[str, str]:
        """2.11.0-beta.9: the item-icon set (``/api/icon?set=…``) of a connected server's version and resource
        packs, ``{key, status}`` (status "就绪" when icons can be drawn; its download starts when needed), e.g. for
        module_FAWE colouring blocks in its 3D preview with the icons' average colour. ``{}`` when unknown."""
        app = self._app
        if app is None or not hasattr(app, "_assets_for") or not hasattr(app, "_overview_data"):
            return {}
        try:
            server = app.server_for(server_id)
            overview = await app._overview_data(server)
            if overview is None:
                return {}
            assets = await app._assets_for(server, overview[1])
        except Exception:     # not connected, no answer: no icons
            LOGGER.debug("读取 %s 的物品材质失败", server_id, exc_info=True)
            return {}
        return {"key": str(assets.key or ""), "status": str(assets.info().get("status", ""))}

    async def block_textures(self, server_id: str, block_ids: list[str],
                             progress: Callable[[int, int], bool | None] | None = None) -> dict[str, Any]:
        """2.11.0-beta.10: the faces of these blocks in the server's resource packs over vanilla (see
        inventory/icons/blocks.py), for module_FAWE's textured 3D preview. ``{status}`` while the textures are
        still being downloaded (``{status: "失败", error}`` when they cannot be), else ``{status: "就绪", tile,
        columns, rows, png, blocks, missing, packs}``. progress(done, total) runs in a worker thread; returning
        False stops it (ValueError)."""
        app = self._app
        if app is None or not hasattr(app, "_assets_for") or not hasattr(app, "_overview_data"):
            return {"status": "失败", "error": "网页模块不支持"}
        server = app.server_for(server_id)
        overview = await app._overview_data(server)
        if overview is None:
            return {"status": "失败", "error": "服务器没有回应"}
        assets = await app._assets_for(server, overview[1])
        info = assets.info()
        if not assets.ready():
            return {"status": str(info.get("status", "")), "error": str(info.get("error", ""))}
        from ..inventory.icons.blocks import block_atlas

        def run() -> dict[str, Any]:
            with assets._render_lock:
                renderer = assets._renderer
                if renderer is None:
                    raise ValueError("材质还没有准备好")
                renderer.layers.tick = 0
                return block_atlas(renderer.layers, block_ids, progress)

        result = await asyncio.to_thread(run)
        return {"status": "就绪", **result, "packs": list(info.get("packs") or []),
                "version": str(info.get("version", ""))}

    def known_ips(self, name: str, days: float = 90) -> list[str]:
        """2.11.0-beta.10: IPs the player logged in from or had sessions from (newest first, at most 100), e.g. for
        module_FAWE locking a decompression-bomb uploader's IPs out of uploading."""
        store = getattr(self._app, "store", None) if self._app is not None else None
        connection = getattr(store, "_connection", None)
        if connection is None:
            return []
        import time
        since = time.time() - days * 86400
        rows = connection.execute(
            "SELECT ip, MAX(at) AS last FROM (SELECT ip, at FROM login_events WHERE account = ? AND ok = 1 AND at >= ? "
            "UNION ALL SELECT ip, last_seen AS at FROM sessions WHERE name = ? COLLATE NOCASE AND last_seen >= ?) "
            "WHERE ip != '' GROUP BY ip ORDER BY last DESC LIMIT 100",
            (name.casefold(), since, name, since)).fetchall()
        return [str(row[0]) for row in rows]

    def security_alert(self, kind: str, player: str, detail: dict[str, Any] | None = None, *, ip: str = "",
                       server: str = "") -> None:
        """2.11.0-beta.11: a silent alert for the management team (敏感操作记录 → 安全提醒). kind: xss, link
        (others are filed as "other"). The player is not told and does not see it among their own records."""
        if self._audit is None:
            return
        from ..audit.store import ACTIONS, SECURITY_ACTOR
        action = f"security.{kind}" if f"security.{kind}" in ACTIONS else "security.other"
        self._audit(SECURITY_ACTOR, "system", action, target="", server=server, ip=ip,
                    detail={"player": player, **({"kind": kind} if action == "security.other" else {}), **(detail or {})})

    def owners(self) -> frozenset[str]:
        """Case-folded owner IDs (``owner id add``), elevated or not."""
        return self._owners()

    # ------------------------------------------------------------ for features that moved out (2.12.0-beta.1)

    def config_section(self, name: str) -> dict[str, Any]:
        """A section of config_MCwebsite.yml as written (for a module whose settings used to live there)."""
        app = self._app
        raw = getattr(app, "raw_config", None) or {}
        section = raw.get(name) if isinstance(raw, dict) else None
        return dict(section) if isinstance(section, dict) else {}

    def adopt_section(self, context: Any, section: str, untouched: bool) -> dict[str, Any] | None:
        """2.12.0-beta.1, once per module: a module split out of this one got its config_<name>.yml from the
        example (the shell copies it on first load), so an existing setup would quietly fall back to the
        defaults. When ``untouched`` (the module's settings are still the defaults) and config_MCwebsite.yml
        has ``section``, its values are written into the module's file (top-level keys that file has; comments
        kept) and the resulting settings are returned; otherwise None. A marker in the module's data folder
        makes sure it happens once."""
        import json
        marker = context.data_dir / "adopted-config_MCwebsite.txt"
        old = self.config_section(section)
        path = getattr(context, "config_path", None)
        if marker.exists():
            return None
        context.data_dir.mkdir(parents=True, exist_ok=True)
        # only the module's own config_<name>.yml (in the old single-config layout the shell hands out the
        # read-only example of the module itself, which must never be written)
        own = path is not None and Path(path).name == f"config_{context.name}.yml" and Path(path).is_file()
        if not untouched or not old or not own:
            marker.write_text("nothing to adopt\n", encoding="utf-8")
            return None
        lines = Path(path).read_text(encoding="utf-8").splitlines(keepends=True)
        taken: list[str] = []
        for index, line in enumerate(lines):
            found = re.match(r"([A-Za-z_][A-Za-z0-9_]*):(\s*)(\S.*)?$", line.rstrip("\r\n"))
            if not found or found.group(1) not in old:
                continue
            value = old[found.group(1)]
            if not isinstance(value, (bool, int, float, str)):
                continue
            text = ("true" if value else "false") if isinstance(value, bool) else (
                json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value))
            ending = "\r\n" if line.endswith("\r\n") else "\n"
            lines[index] = f"{found.group(1)}: {text}{ending}"
            taken.append(found.group(1))
        if taken:
            Path(path).write_text("".join(lines), encoding="utf-8")
        marker.write_text(f"config_MCwebsite.yml {section}: {', '.join(taken) or '-'}\n", encoding="utf-8")
        if not taken:
            return None
        from app.config.settings import load_yaml
        return load_yaml(Path(path))

    def legacy_option(self, name: str, default: Any = None) -> Any:
        """A setting as module_MCwebsite parsed it from config_MCwebsite.yml (e.g. ``perf_enabled``): for a
        module without its own config file, so an existing setup keeps working as it was configured."""
        return getattr(getattr(self._app, "options", None), name, default)

    @property
    def database_path(self) -> Path | None:
        """website.db, read-only for others: a module copies the rows of its feature from there once."""
        return getattr(self._app, "database_path", None)

    def _legacy(self, table: str, query: str) -> list[Any] | None:
        import sqlite3
        path = self.database_path
        if path is None or not path.is_file() or not re.fullmatch(r"[a-z_]{1,40}", table):
            return None
        # read-only (a URI, so spaces or # in the folder name do no harm)
        connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            return list(connection.execute(query.format(table=table)))
        except sqlite3.OperationalError:   # no such table
            return None
        finally:
            connection.close()

    def legacy_rows(self, table: str) -> list[dict[str, Any]]:
        """Every row of a website.db table as dicts, read-only ([] when there is no such table): what a module
        copies once from the time its feature was part of module_MCwebsite. The table itself is kept."""
        rows = self._legacy(table, "SELECT * FROM {table}")
        return [dict(row) for row in rows] if rows else []

    def legacy_count(self, table: str) -> int:
        """How many rows a website.db table has (0 when there is no such table)."""
        rows = self._legacy(table, "SELECT COUNT(*) FROM {table}")
        return int(rows[0][0]) if rows else 0

    def data_servers(self, integration: str = "") -> list[dict[str, Any]]:
        """Connected game servers that hold player data (optionally only those with that plugin)."""
        return self._app.data_servers(integration) if self._app is not None else []

    def all_servers(self) -> list[dict[str, Any]]:
        """Every connected server including BungeeCord proxies (``role`` "proxy")."""
        return self._app._servers() if self._app is not None else []

    async def plugin_report(self, server: dict[str, Any]) -> dict[str, Any]:
        """web.plugins of a server (cached ~30 s): ``{server, minecraftVersion, plugins: [...]}`` or ``{error}``."""
        if self._app is None:
            return {"error": "网页没有运行"}
        return await self._app.server_plugins(server)

    def auth_server(self) -> dict[str, Any] | None:
        """The server the website checks logins with (AuthMe), if any."""
        return self._app.auth_server() if self._app is not None else None

    def sub_server_view(self, sub: dict[str, Any]) -> dict[str, Any]:
        """How a BungeeCord sub-server is shown (state, address …)."""
        return self._app.sub_server_view(sub) if self._app is not None else {}

    def integration_placeholders(self) -> dict[str, dict[str, str]]:
        """PlaceholderAPI variables the website reads per plugin (config ``placeholders``)."""
        return dict(getattr(getattr(self._app, "options", None), "integration_placeholders", {}) or {})

    @property
    def own_repository(self) -> str:
        """This project's GitHub repository (owner/name)."""
        return str(getattr(getattr(self._app, "options", None), "feedback_repository", "") or "")

    def placeholders_for(self, server: dict[str, Any]) -> dict[str, str]:
        """The PlaceholderAPI variables the website reads on this server (config placeholders + per plugin)."""
        return self._app._placeholders_for(server) if self._app is not None else {}

    def matrix_binding(self, server_id: str, name: str) -> str | None:
        """The Matrix account a player bound on a server (module_MCserver), if any."""
        api = self._app.minecraft() if self._app is not None else None
        return api.binding_for_player(server_id, name) if api is not None else None

    def password_login_possible(self) -> tuple[bool, str]:
        """(can game passwords be checked now, the reason when not)."""
        return self._app.login_state() if self._app is not None else (False, "网页没有运行")

    async def check_game_password(self, viewer: Viewer, password: str) -> None:
        """Checks the viewer's AuthMe password the way the login does (failure limits, login records);
        raises Error 401 / 429 / 503 when it is wrong or cannot be checked."""
        app = self._app
        if app is None:
            raise ApiError(503, "网页没有运行")
        possible, reason = app.login_state()
        if not possible:
            raise ApiError(503, reason)
        since = time.time() - app.options.failure_window_seconds
        if app.store.failures(account=viewer.name, since=since) >= app.options.max_failures_account:
            raise ApiError(429, "失败次数过多，请稍后再试")
        result = await app._request(app.auth_server()["serverId"], "web.auth", {"player": viewer.name, "password": password})
        if not result.get("valid"):
            app.store.record_login(viewer.ip, viewer.name, False)
            raise ApiError(401, "AuthMe 密码错误")

    def account_data(self, name: str) -> dict[str, Any]:
        """What the website keeps about one player, for their data export: ``settings``, ``css``, ``logins``,
        ``audit`` (operations about them) and ``skins`` (each with its ``png`` bytes)."""
        store = getattr(self._app, "store", None)
        if store is None:
            return {}
        skins = []
        for copy in store.skins(name):
            found = store.skin_png(name, copy["id"])
            skins.append({**copy, "png": found[0] if found else b""})
        return {"settings": store.settings(name), "css": store.css(name), "logins": store.logins_of(name),
                "audit": store.audit_entries(about=name, limit=1000), "skins": skins}

    @property
    def session_cookie(self) -> str:
        """Name of the website's login cookie (never forward it to other sites)."""
        from ..core.http import COOKIE
        return COOKIE

    @property
    def sandbox_shim(self) -> bytes:
        """The script a sandboxed page (CSP sandbox, opaque origin) needs so localStorage & co. do not throw."""
        from ..map.routes import SANDBOX_SHIM
        return SANDBOX_SHIM

    @property
    def site_title(self) -> str:
        return str(getattr(getattr(self._app, "options", None), "title", "") or "")

    @property
    def version(self) -> str:
        return str(getattr(self._app, "version", "") or "")

    def require_manage(self, viewer: Viewer, area: str) -> None:
        """403 (with the website's usual text) unless the viewer may manage ``area``."""
        if not viewer.can(area):
            app = self._app
            from ..auth.access import MANAGEMENT_AREAS
            level = app.options.management.get(area, "owner") if app is not None else "owner"
            who = "OP 或 owner" if level == "op" else "已提权的 owner"
            raise ApiError(403, f"只有{who}可以管理{MANAGEMENT_AREAS.get(area, area)}")

    def require_server_op(self, viewer: Viewer, server_id: str) -> None:
        if not viewer.server_op(server_id):
            raise ApiError(403, "你不在这台服务器的 OP 列表里，不能管理它的数据")

    def server_for(self, server_id: str | None, integration: str = "") -> dict[str, Any]:
        """The data server a request names (404 when unknown), else the usual default one (503: none)."""
        if self._app is None:
            raise ApiError(503, "网页没有运行")
        return self._app.server_for(server_id, integration)

    async def online_players(self, server: dict[str, Any]) -> list[str] | None:
        """Names of the players online on a server (cached a few seconds), None when it cannot tell."""
        if self._app is None:
            return None
        try:
            result = await self._app._overview_data(server)
        except ApiError:
            return None
        if result is None:
            return None
        return [str(p.get("name", "")) for p in (result[1] or {}).get("players") or [] if p.get("name")]

    def networks(self) -> list[dict[str, Any]]:
        """BungeeCord networks: ``{proxyId, servers: [{name, serverId}]}``."""
        return self._app.networks() if self._app is not None else []

    def bind(self, audit: Callable[..., None] | None, owners: Callable[[], frozenset[str]], app: Any = None) -> None:
        self._audit = audit
        self._owners = owners
        self._app = app

    # ------------------------------------------------------------ 多服运算排行榜 (2.10.0)

    def combo_score(self, board: str, period: str, player: str) -> float | None:
        """The player's result on a 多服运算排行榜 (its id or name) for an ajLeaderboards period, as last
        worked out (an old result is worked out again in the background); None when there is none."""
        app = self._app
        if app is None or not hasattr(app, "combo_score"):
            return None
        return app.combo_score(board, period, player)

    def combo_boards(self) -> list[dict[str, Any]]:
        """[{id, label}] of every 多服运算排行榜."""
        app = self._app
        if app is None or getattr(app, "store", None) is None:
            return []
        return [{"id": b["id"], "label": b["label"]} for b in app.store.combo_boards()]

    # ------------------------------------------------------------ more helpers (2.1.0)

    def avatar_url(self, name: str) -> str:
        """The player's head (from the skin) as shown on the website."""
        from urllib.parse import quote
        return f"/api/head/{quote(name)}.png"

    def inventory_shared(self, owner: str, viewer: str, server_id: str) -> bool:
        """Whether an extension lets ``viewer`` see ``owner``'s inventory on that
        server (module_social: the owner put {{inventory}} on a profile the
        viewer may open)."""
        for extension in self._extensions.values():
            method = getattr(extension, "shares_inventory", None)
            try:
                if callable(method) and method(owner, viewer, server_id):
                    return True
            except Exception:   # noqa: BLE001 - an extension must not break the inventory
                continue
        return False

    def remember_skin(self, name: str, texture_url: str) -> None:
        """A skin texture a server reported for a player (keeps heads current)."""
        if self._app is not None:
            self._app.remember_skin_texture(name, texture_url)

    def birthday(self, name: str, *, any_visibility: bool = False) -> str:
        """"M月D日" of a public birthday, or "". ``any_visibility``: also a private one
        (the caller decides who may see it, e.g. module_social's privacy settings).
        From module_birthday (2.12.0-beta.1); "" without it."""
        extension = self._extensions.get("birthday")
        try:
            return str(extension.birthday_text(name, raw=any_visibility)) if extension is not None else ""
        except Exception:   # noqa: BLE001 - optional
            return ""

    def birthday_public(self, name: str) -> bool | None:
        """The birthday's own public switch; None when the player has not set one (or no module_birthday)."""
        extension = self._extensions.get("birthday")
        try:
            return extension.birthday_public(name) if extension is not None else None
        except Exception:   # noqa: BLE001 - optional
            return None

    def online_sessions(self, name: str) -> float:
        """When the player last used the website (0: not in the session table)."""
        app = self._app
        if app is None:
            return 0.0
        rows = app.store.sessions_of(name)
        return max((row["last_seen"] for row in rows), default=0.0)

    # ------------------------------------------------------------ appearance (2.4.0)

    def viewer_settings(self, name: str) -> dict[str, Any]:
        """The player's own 3D skin viewer settings (皮肤组件 → ⚙: background, pose…);
        {} = the defaults."""
        app = self._app
        if app is None:
            return {}
        viewer = app.store.settings(name).get("viewer")
        return dict(viewer) if isinstance(viewer, dict) else {}

    def css_slots(self, name: str) -> list[dict[str, Any]]:
        """The player's three CSS slots: ``slot``, ``title``, ``empty`` (not the CSS)."""
        app = self._app
        slots = app.store.css_slots(name) if app is not None else {}
        return [{"slot": n, "title": slots.get(n, {}).get("title", ""),
                 "empty": not slots.get(n, {}).get("css", "").strip()} for n in (1, 2, 3)]

    def css_slot(self, name: str, slot: int) -> str:
        """The CSS in one of the player's slots ("" when empty)."""
        app = self._app
        if app is None or slot not in (1, 2, 3):
            return ""
        return app.store.css_slots(name).get(slot, {}).get("css", "")

    def css_active(self, name: str) -> str:
        """The CSS the player's own website uses now (their enabled slot; "" = the default look
        or custom CSS switched off). 2.5.0+"""
        app = self._app
        if app is None or not app.options.allow_css:
            return ""
        slots, active = app._css_state(name)
        return slots.get(active, {}).get("css", "")

    def servers(self) -> list[dict[str, Any]]:
        """Connected data servers (``serverId``, ``displayName``, ``integrations``, ``features``)."""
        return self._app.data_servers() if self._app is not None else []

    async def request(self, server_id: str, action: str, data: dict[str, Any], timeout: float = 10) -> dict[str, Any]:
        """A plugin request (raises Error 503 when it fails)."""
        if self._app is None:
            raise ApiError(503, "网页没有运行")
        return await self._app._request(server_id, action, data, timeout=timeout)
