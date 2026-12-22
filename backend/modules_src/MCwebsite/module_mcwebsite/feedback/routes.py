"""The feedback widget: versions (for bug reports), a link to GitHub issues,
and for OP / owner a notice when new issues were opened."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any

from aiohttp import web

from ..core.http import LOGGER
from ..core.records import Session

TEMPLATE = "feedback.yml"
NEW_ISSUE_GRACE = 7 * 86400  # never-seen accounts: issues of the last week count as new


def _shell_version() -> str:
    try:
        from app import __version__
    except ImportError:
        return ""
    return str(__version__)


def _timestamp(text: str) -> float:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


class FeedbackRoutes:
    """/api/widget/feedback and POST /api/feedback/seen."""

    def _repository_links(self) -> dict[str, str]:
        repo = self.options.feedback_repository
        if not repo:
            return {}
        base = f"https://github.com/{repo}"
        return {"repository": base, "newIssue": f"{base}/issues/new?template={TEMPLATE}", "issues": f"{base}/issues"}

    def _feedback_seen(self, name: str) -> float:
        seen = self.store.settings(name).get("feedbackSeen")
        return float(seen) if isinstance(seen, (int, float)) else time.time() - NEW_ISSUE_GRACE

    def refresh_issues(self) -> None:
        """Starts a background refresh when the cached list is older than feedback.check_minutes."""
        every = self.options.feedback_check_seconds
        if not every or not self.options.feedback_repository or self._issue_task is not None:
            return
        if time.time() - self._issues.get("checked", 0) < every:
            return
        self._issue_task = asyncio.create_task(self._fetch_issues())
        self._issue_task.add_done_callback(lambda _: setattr(self, "_issue_task", None))

    async def _fetch_issues(self) -> None:
        from app.updates.releases import fetch_github_json

        url = (f"https://api.github.com/repos/{self.options.feedback_repository}/issues"
               "?state=open&sort=created&direction=desc&per_page=30")
        try:
            data = await fetch_github_json(url, self.http)
        except Exception as error:  # noqa: BLE001 - shown in the widget
            self._issues = {**self._issues, "checked": time.time(), "error": str(error) or type(error).__name__}
            LOGGER.info("读取 GitHub issue 失败：%s", self._issues["error"])
            return
        issues = []
        for item in data if isinstance(data, list) else []:
            if not isinstance(item, dict) or "pull_request" in item:
                continue
            issues.append({
                "number": item.get("number"), "title": str(item.get("title", ""))[:200],
                "url": str(item.get("html_url", "")), "author": str((item.get("user") or {}).get("login", "")),
                "created": _timestamp(str(item.get("created_at", ""))),
                "labels": [str(label.get("name", "")) for label in item.get("labels") or [] if isinstance(label, dict)],
                "comments": item.get("comments", 0),
            })
        self._issues = {"checked": time.time(), "items": issues, "error": ""}

    def feedback_unread(self, session: Session) -> int:
        if not self.can_manage(session, "feedback"):
            return 0
        self.refresh_issues()
        seen = self._feedback_seen(session.name)
        return sum(1 for issue in self._issues.get("items", []) if issue["created"] > seen)

    async def _widget_feedback(self, session: Session) -> dict[str, Any]:
        servers = []
        for server in self._servers():
            entry = {"name": server["displayName"], "plugin": server.get("pluginVersion", ""),
                     "platform": server.get("platform", "")}
            try:
                overview = await self._overview_data(server)
            except Exception:  # noqa: BLE001 - versions are still useful without it
                overview = None
            if overview:
                entry["minecraft"] = overview[1].get("minecraftVersion", "")
            servers.append(entry)
        result: dict[str, Any] = {
            "versions": {"shell": _shell_version(), "website": self.version,
                         "mcserver": self._mcserver_version()},
            "modules": self._module_versions(),
            "servers": servers,
            "links": self._repository_links(),
        }
        if self.can_manage(session, "feedback"):
            self.refresh_issues()
            seen = self._feedback_seen(session.name)
            items = [{**issue, "new": issue["created"] > seen, "created": int(issue["created"] * 1000)}
                     for issue in self._issues.get("items", [])]
            result["issues"] = {
                "items": items, "unread": sum(1 for i in items if i["new"]),
                "checked": int(self._issues.get("checked", 0) * 1000), "error": self._issues.get("error", ""),
                "enabled": bool(self.options.feedback_check_seconds and self.options.feedback_repository),
            }
        return result

    def _module_versions(self) -> list[dict[str, str]]:
        """Every loaded backend module; older shells (no context.modules) get the two this module knows."""
        listing = getattr(self, "loaded_modules", None)
        if callable(listing):
            try:
                result = [{"name": str(m["name"]), "version": str(m["version"]), "state": str(m.get("state", ""))}
                          for m in listing()]
                off = getattr(self, "disabled_modules", None)
                if callable(off):   # shell 2.9.0+: "--name" modules, not loaded
                    result += [{"name": str(m["origin"]), "version": str(m["version"]), "state": "disabled"} for m in off()]
                return result
            except Exception:  # noqa: BLE001 - fall back to what this module knows
                pass
        modules = [{"name": "MCserver", "version": self._mcserver_version(), "state": "running"},
                   {"name": "MCwebsite", "version": self.version, "state": "running"}]
        return [m for m in modules if m["version"]]

    async def feedback_modules(self, request: web.Request) -> web.StreamResponse:
        """The module map: installed modules (running, failed, "--" disabled) and the ones only on GitHub,
        with what each needs. Shells before 2.12.0-beta.9 give no relations and no GitHub list."""
        self._require(request, player=True)
        modules: dict[str, dict[str, Any]] = {}
        listing = getattr(self, "loaded_modules", None)
        for entry in (listing() if callable(listing) else []):
            modules[str(entry["name"]).casefold()] = {
                "name": str(entry["name"]), "version": str(entry.get("version", "")), "state": str(entry.get("state", "")),
                "description": str(entry.get("description", "")), "relations": entry.get("relations")}
        off = getattr(self, "disabled_modules", None)
        for entry in (off() if callable(off) else []):
            name = str(entry.get("name", "?"))
            modules.setdefault(name.casefold(), {
                "name": name, "version": str(entry.get("version", "")), "state": "disabled", "origin": str(entry.get("origin", "")),
                "description": str(entry.get("description", "")), "relations": entry.get("relations")})
        catalog_error, has_catalog = "", False
        catalog = getattr(self, "module_catalog", None)
        if callable(catalog):
            try:
                releases = await asyncio.wait_for(catalog(), 20)
                has_catalog = True
            except Exception as error:  # noqa: BLE001 - shown in the dialog
                releases, catalog_error = [], str(error) or type(error).__name__
            for release in releases:
                key = str(release["name"]).casefold()
                if key in modules:
                    modules[key]["latest"] = str(release.get("version", ""))
                    modules[key]["url"] = str(release.get("url", ""))
                    if not modules[key].get("relations"):
                        modules[key]["relations"] = release.get("relations")
                    continue
                modules[key] = {"name": str(release["name"]), "version": "", "latest": str(release.get("version", "")),
                                "state": "available", "url": str(release.get("url", "")),
                                "description": str(release.get("description", "")), "relations": release.get("relations")}
        return web.json_response({"modules": list(modules.values()), "catalog": has_catalog, "catalogError": catalog_error})

    def _mcserver_version(self) -> str:
        api = self.minecraft()
        module = getattr(api, "_module", None)
        context = getattr(module, "context", None)
        return str(getattr(context, "version", "") or "")

    async def feedback_seen(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        settings = self.store.settings(session.name)
        settings["feedbackSeen"] = time.time()
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True})
