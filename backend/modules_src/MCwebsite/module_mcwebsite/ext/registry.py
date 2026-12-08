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
    list of dicts ``{id, title, tier, description, min_w, min_h, w, h, dependencies}``;
    ``id`` must start with ``<name>_``; ``tier`` is guest / player / op / owner;
    ``dependencies`` is ``{modules: [...], plugins: [...], optional: [...]}``.
``static_dir``
    folder served at ``/ext/<name>/`` (no listing, no dot files).
``script``
    file in ``static_dir``: an ES module exporting ``RENDERERS = {widget id: render(data, {reload})}``;
    it may import ``/assets/js/core.js`` and ``/assets/js/codeedit.js``.
``async widget(widget_id, viewer) -> dict``
    data for one widget (viewer: :class:`Viewer`).
``async handle(method, path, viewer, data, query) -> dict``
    ``/api/ext/<name>/<path>``; ``data`` is the JSON body (or {}); raise
    ``website.Error(status, message)`` for an error answer.
``async account_rows(viewer) -> list[(label, value)]`` (optional)
    extra lines for the 账号信息 widget.
``visible(widget_id, role) -> bool`` (optional)
    hides a widget (e.g. a feature turned off).
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.http import ApiError
from ..core.records import rank

NAME = re.compile(r"[a-z][a-z0-9_]{1,15}")
TIERS = ("guest", "player", "op", "owner")


@dataclass(frozen=True, slots=True)
class Viewer:
    """Who is asking (for an extension)."""

    name: str
    role: str        # guest / player / op / owner
    guest: bool
    ip: str = ""

    @property
    def is_op(self) -> bool:
        return rank(self.role) >= rank("op")


class WebsiteAPI:
    """Shared with other modules as service "website"."""

    #: raise website.Error(status, message) from an extension's handle()
    Error = ApiError
    Viewer = Viewer

    def __init__(self) -> None:
        self._extensions: dict[str, Any] = {}
        self._audit: Callable[..., None] | None = None
        self._owners: Callable[[], frozenset[str]] = frozenset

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

    def owners(self) -> frozenset[str]:
        """Names (case-folded) configured as website owners."""
        return self._owners()

    def bind(self, audit: Callable[..., None] | None, owners: Callable[[], frozenset[str]]) -> None:
        self._audit = audit
        self._owners = owners
