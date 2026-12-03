"""Checks GitHub Releases for newer plugin/backend versions.

One repository holds two kinds of releases:

* the backend shell (and the MC plugin): tags ``v<version>``;
* each module on its own: tags ``module-<Name>-v<version>`` (see modupdate.py).
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import aiohttp

if TYPE_CHECKING:
    from .network import RouteSessions

LOGGER = logging.getLogger("matrix_bridge.updates")
_VERSION = re.compile(
    r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?"
)


def parse_version(value: str) -> tuple | None:
    """Semver-style key; a release sorts after its pre-releases."""
    match = _VERSION.fullmatch(value.strip())
    if match is None:
        return None
    major, minor, patch, pre = match.groups()
    if pre is None:
        pre_key: tuple = ((1,),)
    else:
        pre_key = ((0,), *(
            (0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in pre.split(".")
        ))
    return (int(major), int(minor), int(patch), pre_key)


def is_newer(candidate: str, current: str) -> bool:
    new_key, old_key = parse_version(candidate), parse_version(current)
    return new_key is not None and old_key is not None and new_key > old_key


@dataclass(frozen=True, slots=True)
class ReleaseAsset:
    name: str
    url: str
    size: int
    digest: str  # "sha256:<hex>" or "" when GitHub did not provide one


@dataclass(frozen=True, slots=True)
class ReleaseInfo:
    tag: str
    url: str
    prerelease: bool
    assets: tuple[ReleaseAsset, ...] = field(default=())
    notes: str = ""

    @property
    def version(self) -> str:
        return self.tag[1:] if self.tag.startswith("v") else self.tag

    def asset(self, prefix: str, suffix: str) -> ReleaseAsset | None:
        return next(
            (a for a in self.assets if a.name.startswith(prefix) and a.name.endswith(suffix)),
            None,
        )


class _HttpStatusError(Exception):
    pass


# GitHub answers 403 / 429 when this IP used up its API quota; another route
# (another exit IP) usually still works.
RATE_LIMIT_STATUSES = {403, 429}
GITHUB_HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "MatrixChatBridge-update-check",
}


async def fetch_github_json(url: str, sessions: "RouteSessions | None") -> object:
    """GET a GitHub API URL; rate-limited answers try the next route."""
    from .network import RetryOtherRoute

    async def fetch(session: aiohttp.ClientSession) -> object:
        async with session.get(
            url, headers=GITHUB_HEADERS, timeout=aiohttp.ClientTimeout(total=15)
        ) as response:
            if response.status in RATE_LIMIT_STATUSES:
                reset = response.headers.get("X-RateLimit-Reset", "")
                note = f"（限额重置时间 {time.strftime('%H:%M', time.localtime(int(reset)))}）" if reset.isdigit() else ""
                raise RetryOtherRoute(f"GitHub 返回 HTTP {response.status}，可能是该线路 IP 的访问次数已用完{note}")
            if response.status != 200:
                raise _HttpStatusError(f"GitHub 返回 HTTP {response.status}")
            return await response.json()

    if sessions is not None:
        return await sessions.request(fetch)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        return await fetch(session)


def release_info(item: dict, tag: str | None = None) -> "ReleaseInfo":
    return ReleaseInfo(
        tag or str(item.get("tag_name", "")),
        str(item.get("html_url", "")),
        bool(item.get("prerelease")),
        _assets(item.get("assets")),
        str(item.get("body") or ""),
    )


class UpdateChecker:
    def __init__(
        self,
        repository: str,
        include_prereleases: bool,
        interval_hours: int,
        sessions: "RouteSessions | None" = None,
    ):
        self.repository = repository
        self.include_prereleases = include_prereleases
        self.interval_seconds = interval_hours * 3600
        self.sessions = sessions
        self._cached: ReleaseInfo | None = None
        self._checked_at = 0.0

    @property
    def cached(self) -> ReleaseInfo | None:
        """The last result, without touching the network."""
        return self._cached

    async def _fetch_releases(self, url: str) -> object:
        return await fetch_github_json(url, self.sessions)

    async def latest(self, force: bool = False) -> ReleaseInfo | None:
        if (
            not force
            and self._checked_at
            and time.monotonic() - self._checked_at < self.interval_seconds
        ):
            return self._cached
        # Module releases share the list, so look further back than before.
        url = f"https://api.github.com/repos/{self.repository}/releases?per_page=100"
        try:
            releases = await self._fetch_releases(url)
        except Exception as error:  # network trouble must never break notices
            LOGGER.warning("检查更新失败: %s", error or type(error).__name__)
            return self._cached
        best: ReleaseInfo | None = None
        for item in releases if isinstance(releases, list) else []:
            if not isinstance(item, dict) or item.get("draft"):
                continue
            if item.get("prerelease") and not self.include_prereleases:
                continue
            tag = str(item.get("tag_name", ""))
            if parse_version(tag) is None:  # module-<Name>-v… tags never match
                continue
            if best is None or is_newer(tag, best.tag):
                best = release_info(item, tag)
        self._cached = best
        self._checked_at = time.monotonic()
        return best

    async def describe(self, current_version: str) -> str:
        """One line for status reports."""
        if parse_version(current_version) is None:
            return "未知版本，无法比较"
        latest = await self.latest()
        if latest is None:
            return "检查失败或暂无发布"
        if is_newer(latest.tag, current_version):
            return f"有新版本 {latest.tag} {latest.url}"
        return "已是最新"


def _assets(raw: object) -> tuple[ReleaseAsset, ...]:
    assets = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", ""))
        url = str(item.get("browser_download_url", ""))
        if not name or not url.startswith("https://"):
            continue
        size = item.get("size")
        assets.append(ReleaseAsset(
            name, url, size if isinstance(size, int) else 0, str(item.get("digest") or "")
        ))
    return tuple(assets)
