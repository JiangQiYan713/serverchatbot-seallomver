"""Newest published version of a plugin, found from what its plugin.yml says.

Order: a source known for this plugin, then the plugin.yml website (SpigotMC,
Modrinth, Hangar, GitHub), then a search by name on Modrinth and Hangar
(only an exact name match counts). Results are cached (memory + a JSON file)
and looked up in the background; the widget shows what is known so far.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp

from app.network import RouteSessions, read_limited
from app.updates.versions import parse_version

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite")
MAX_JSON = 2 * 1024 * 1024
HEADERS = {"User-Agent": "MatrixChatBridge-Website (plugin version check)", "Accept": "application/json"}

# Plugins whose plugin.yml has no usable website.
KNOWN = {
    "AuthMe": "github:AuthMe/AuthMeReloaded",
    "PlaceholderAPI": "hangar:PlaceholderAPI",
    "SkinsRestorer": "modrinth:skinsrestorer",
    "OpenInv": "github:Jikoo/OpenInv",
    "dynmap": "modrinth:dynmap",
    "LuckPerms": "modrinth:luckperms",
    "Vault": "github:MilkBowl/Vault",
    "EssentialsX": "github:EssentialsX/Essentials",
    "WorldEdit": "modrinth:worldedit",
    "WorldGuard": "modrinth:worldguard",
    "spark": "modrinth:spark",
    "ViaVersion": "modrinth:viaversion",
    "ViaBackwards": "modrinth:viabackwards",
    "Geyser-Spigot": "modrinth:geyser",
    "floodgate": "modrinth:floodgate",
    "CoreProtect": "modrinth:coreprotect",
    "Multiverse-Core": "modrinth:multiverse-core",
    "ProtocolLib": "github:dmulloy2/ProtocolLib",
}
SPIGOT = re.compile(r"spigotmc\.org/resources/(?:[^/]*\.)?(\d+)", re.I)
MODRINTH = re.compile(r"modrinth\.com/(?:plugin|mod|project|datapack)/([A-Za-z0-9_.-]+)", re.I)
HANGAR = re.compile(r"hangar\.papermc\.io/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)
GITHUB = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)
SERVER_LOADERS = {"bukkit", "spigot", "paper", "purpur", "folia"}
PRERELEASE = re.compile(r"snapshot|alpha|beta|pre|rc|dev|build|-b\d", re.I)
# Set per lookup task: someone running a snapshot / beta wants to hear about newer ones too.
WANTS_PRERELEASE: contextvars.ContextVar[bool] = contextvars.ContextVar("wants_prerelease", default=False)
# Forks that keep the upstream name and website but publish elsewhere.
FORKS = [("Slimefun", re.compile(r"\d{4}\.\d+"), "github:SlimefunGuguProject/Slimefun4")]


# In this project's release notes (2.7.2): the version each edition's code last changed in, e.g.
# <!-- plugin-code: paper=2.6.0 proxy=2.7.0 -->; a newer release with the same code is only a version bump.
PLUGIN_CODE = re.compile(r"<!--\s*plugin-code:([^>]*)-->")


def plugin_code(body: str) -> dict[str, str]:
    match = PLUGIN_CODE.search(body or "")
    if not match:
        return {}
    pairs = (part.split("=", 1) for part in match.group(1).split() if "=" in part)
    return {k.strip(): v.strip().removeprefix("v") for k, v in pairs if k.strip() in {"paper", "proxy"} and v.strip()}


def code_unchanged(installed: str, code_since: str) -> bool:
    """True when the installed version already has the code of the newest release."""
    a = parse_version(re.sub(r"^[vV]", "", installed.split(" ")[0]))
    b = parse_version(re.sub(r"^[vV]", "", code_since))
    return a is not None and b is not None and a >= b


class LookupFailed(Exception):
    pass


def same_version(installed: str, latest: str) -> bool:
    def clean(text: str) -> str:
        return re.sub(r"^[vV]", "", text.strip()).split("+")[0].split(" ")[0].casefold()

    return clean(installed) == clean(latest) or clean(latest) in clean(installed).split("-")


def compare(installed: str, latest: str) -> str:
    """'latest' / 'outdated' / 'newer' / 'different' (versions that do not parse)."""
    if same_version(installed, latest):
        return "latest"
    a = parse_version(re.sub(r"^[vV]", "", installed.split(" ")[0]))
    b = parse_version(re.sub(r"^[vV]", "", latest.split(" ")[0]))
    if a is not None and b is not None:
        return "outdated" if b > a else "newer"
    return "different"


class LatestVersions:
    def __init__(self, http: RouteSessions, cache_file: Path, cache_seconds: int, own_repository: str):
        self.http = http
        self.cache_file = cache_file
        self.cache_seconds = cache_seconds
        self.own_repository = own_repository
        self._cache: dict[str, dict[str, Any]] = {}
        self._pending: set[str] = set()
        self._semaphore = asyncio.Semaphore(4)
        self._tasks: set[asyncio.Task[Any]] = set()
        try:
            loaded = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._cache = {k: v for k, v in loaded.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------ public

    def known(self, plugin: dict[str, Any]) -> dict[str, Any] | None:
        entry = self._cache.get(self._key(plugin))
        if entry is None:
            return None
        return entry

    def checking(self, plugin: dict[str, Any]) -> bool:
        return self._key(plugin) in self._pending

    def schedule(self, plugins: list[dict[str, Any]], *, force: bool = False) -> int:
        """Starts background lookups for plugins without a fresh answer."""
        started = 0
        now = time.time()
        for plugin in plugins:
            key = self._key(plugin)
            entry = self._cache.get(key)
            fresh = entry is not None and now - entry.get("checked", 0) < (
                self.cache_seconds if entry.get("version") else min(self.cache_seconds, 3600))
            if key in self._pending or (fresh and not force):
                continue
            self._pending.add(key)
            task = asyncio.create_task(self._run(key, dict(plugin)))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            started += 1
        return started

    # ------------------------------------------------------------ lookups

    @staticmethod
    def _key(plugin: dict[str, Any]) -> str:
        return f"{plugin.get('name', '')}|{plugin.get('website', '')}"

    async def _run(self, key: str, plugin: dict[str, Any]) -> None:
        try:
            async with self._semaphore:
                try:
                    found = await self.lookup(plugin)
                except Exception as error:  # noqa: BLE001 - recorded for the widget
                    found = {"error": str(error) or type(error).__name__}
            self._cache[key] = {**found, "checked": time.time()}
            self._save()
        finally:
            self._pending.discard(key)

    def _save(self) -> None:
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._cache, ensure_ascii=False), encoding="utf-8")
            temporary.replace(self.cache_file)
        except OSError as error:
            LOGGER.debug("保存插件版本缓存失败：%s", error)

    def sources(self, plugin: dict[str, Any]) -> list[str]:
        """Candidate sources, most reliable first."""
        name = str(plugin.get("name", ""))
        website = str(plugin.get("website", ""))
        found: list[str] = []
        if name == "MatrixChatBridge" and self.own_repository:
            found.append(f"github-tags:{self.own_repository}")
        version = str(plugin.get("version", ""))
        for fork_name, pattern, source in FORKS:
            if name == fork_name and pattern.fullmatch(version):
                found.append(source)
        if name in KNOWN:
            found.append(KNOWN[name])
        if match := SPIGOT.search(website):
            found.append(f"spigot:{match.group(1)}")
        if match := MODRINTH.search(website):
            found.append(f"modrinth:{match.group(1)}")
        if match := HANGAR.search(website):
            found.append(f"hangar:{match.group(2)}")
        if match := GITHUB.search(website):
            found.append(f"github:{match.group(1)}/{match.group(2).removesuffix('.git')}")
        found += [f"search-modrinth:{name}", f"search-hangar:{name}"]
        return list(dict.fromkeys(found))

    async def lookup(self, plugin: dict[str, Any]) -> dict[str, Any]:
        errors = []
        WANTS_PRERELEASE.set(bool(PRERELEASE.search(str(plugin.get("version", "")))))
        for source in self.sources(plugin):
            kind, _, value = source.partition(":")
            try:
                result = await getattr(self, f"_{kind.replace('-', '_')}")(value)
            except LookupFailed as error:
                errors.append(f"{kind}: {error}")
                continue
            if result:
                return {**result, "source": kind.removeprefix("search-")}
        return {"error": "；".join(errors[-2:]) or "没有找到发布页面"}

    async def _get(self, url: str, *, github: bool = False) -> Any:
        from app.network import RetryOtherRoute

        async def fetch(session: Any) -> Any:
            async with session.get(url, headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as response:
                if github and response.status in {403, 429}:
                    raise RetryOtherRoute(f"GitHub 返回 HTTP {response.status}")
                if response.status == 404:
                    raise LookupFailed("未找到")
                if response.status != 200:
                    raise LookupFailed(f"HTTP {response.status}")
                data = await read_limited(response, MAX_JSON)
                if data is None:
                    raise LookupFailed("回应过大")
                text = data.decode("utf-8", "replace")
                try:
                    return json.loads(text)
                except ValueError:
                    return text.strip()

        try:
            return await self.http.request(fetch)
        except LookupFailed:
            raise
        except Exception as error:  # network errors on every route
            raise LookupFailed(str(error) or type(error).__name__) from error

    async def _spigot(self, resource: str) -> dict[str, Any] | None:
        data = await self._get(f"https://api.spiget.org/v2/resources/{resource}/versions/latest")
        if isinstance(data, dict) and data.get("name"):
            return {"version": str(data["name"]), "url": f"https://www.spigotmc.org/resources/{resource}/"}
        return None

    async def _modrinth(self, slug: str) -> dict[str, Any] | None:
        versions = await self._get(f"https://api.modrinth.com/v2/project/{quote(slug)}/version")
        if not isinstance(versions, list):
            return None
        for version in versions:  # newest first
            loaders = {str(x).casefold() for x in version.get("loaders") or []}
            if loaders & SERVER_LOADERS and (version.get("version_type") == "release" or WANTS_PRERELEASE.get()):
                return {"version": str(version.get("version_number", "")),
                        "url": f"https://modrinth.com/project/{slug}",
                        **({"prerelease": True} if version.get("version_type") != "release" else {})}
        for version in versions:
            if {str(x).casefold() for x in version.get("loaders") or []} & SERVER_LOADERS:
                return {"version": str(version.get("version_number", "")),
                        "url": f"https://modrinth.com/project/{slug}", "prerelease": True}
        return None

    async def _hangar(self, slug: str) -> dict[str, Any] | None:
        data = await self._get(f"https://hangar.papermc.io/api/v1/projects/{quote(slug)}/latestrelease")
        if isinstance(data, str) and data and len(data) < 80:
            return {"version": data, "url": f"https://hangar.papermc.io/search?query={quote(slug)}"}
        return None

    async def _github(self, repository: str) -> dict[str, Any] | None:
        try:
            data = await self._get(f"https://api.github.com/repos/{repository}/releases/latest", github=True)
        except LookupFailed:
            data = None
        if not isinstance(data, dict):  # no full release yet: newest pre-release
            listing = await self._get(f"https://api.github.com/repos/{repository}/releases?per_page=10", github=True)
            data = next((r for r in listing if isinstance(r, dict) and not r.get("draft")
                         and str(r.get("tag_name", "")).startswith(("v", "V", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"))),
                        None) if isinstance(listing, list) else None
        if isinstance(data, dict) and data.get("tag_name"):
            return {"version": str(data["tag_name"]).removeprefix("v"), "url": str(data.get("html_url", "")),
                    **({"prerelease": True} if data.get("prerelease") else {})}
        return None

    async def _github_tags(self, repository: str) -> dict[str, Any] | None:
        """This project: plugin releases are tagged v<version> (pre-releases
        included); module releases (module-…) are skipped."""
        listing = await self._get(f"https://api.github.com/repos/{repository}/releases?per_page=50", github=True)
        best = None
        for release in listing if isinstance(listing, list) else []:
            tag = str(release.get("tag_name", ""))
            key = parse_version(tag) if tag.startswith("v") and not release.get("draft") else None
            if key is not None and (best is None or key > best[0]):
                best = (key, release)
        if best is None:
            return None
        release = best[1]
        code = plugin_code(str(release.get("body") or ""))
        return {"version": str(release["tag_name"]).removeprefix("v"), "url": str(release.get("html_url", "")),
                **({"prerelease": True} if release.get("prerelease") else {}),
                **({"codeSince": code} if code else {})}

    async def _search_modrinth(self, name: str) -> dict[str, Any] | None:
        facets = quote(json.dumps([["categories:bukkit", "categories:spigot", "categories:paper", "categories:purpur"]]))
        data = await self._get(f"https://api.modrinth.com/v2/search?limit=5&query={quote(name)}&facets={facets}")
        for hit in (data or {}).get("hits", []) if isinstance(data, dict) else []:
            if name.casefold() in {str(hit.get("title", "")).casefold(), str(hit.get("slug", "")).casefold()}:
                return await self._modrinth(str(hit["slug"]))
        return None

    async def _search_hangar(self, name: str) -> dict[str, Any] | None:
        data = await self._get(f"https://hangar.papermc.io/api/v1/projects?limit=5&q={quote(name)}")
        for project in (data or {}).get("result", []) if isinstance(data, dict) else []:
            if str(project.get("name", "")).casefold() == name.casefold():
                namespace = project.get("namespace") or {}
                found = await self._hangar(str(namespace.get("slug") or project["name"]))
                if found:
                    owner = namespace.get("owner", "")
                    found["url"] = f"https://hangar.papermc.io/{owner}/{namespace.get('slug', name)}" if owner else found["url"]
                return found
        return None
