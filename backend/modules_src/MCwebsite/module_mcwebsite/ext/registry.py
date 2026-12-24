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
    ``id`` must start with ``<name>_``; ``tier`` is guest / player / op / owner;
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
``async public(path, ip) -> website.PublicFile | None`` (optional, 2.11.0-beta.12)
    ``/pub/<name>/<path>`` **without login** (e.g. resource pack downloads for the Minecraft client);
    None = 404. Only for things meant to be public.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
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
            if not str(widget.get("id", "")).startswith(name + "_") or widget.get("tier") not in TIERS:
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

    def audit(self, viewer: Viewer, action: str, *, target: str = "", detail: dict[str, Any] | None = None) -> None:
        """Adds a line to the website's sensitive-operation log (敏感操作记录)."""
        if self._audit is not None:
            self._audit(viewer.name, viewer.role, action, target=target, ip=viewer.ip, detail=detail or {})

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
        (the caller decides who may see it, e.g. module_social's privacy settings)."""
        app = self._app
        if app is None:
            return ""
        try:
            return app.birthday_text(name, raw=any_visibility)
        except Exception:   # noqa: BLE001 - optional
            return ""

    def birthday_public(self, name: str) -> bool | None:
        """The birthday's own public switch; None when the player has not set one."""
        app = self._app
        if app is None or not app.options.birthdays_enabled:
            return None
        entry = app.store.birthday(name)
        return None if entry is None else bool(entry["public"])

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
