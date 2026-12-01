"""Checks GitHub Releases for newer plugin/backend versions."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import aiohttp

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
class ReleaseInfo:
    tag: str
    url: str
    prerelease: bool


class UpdateChecker:
    def __init__(self, repository: str, include_prereleases: bool, interval_hours: int):
        self.repository = repository
        self.include_prereleases = include_prereleases
        self.interval_seconds = interval_hours * 3600
        self._cached: ReleaseInfo | None = None
        self._checked_at = 0.0

    async def latest(self) -> ReleaseInfo | None:
        if self._checked_at and time.monotonic() - self._checked_at < self.interval_seconds:
            return self._cached
        url = f"https://api.github.com/repos/{self.repository}/releases?per_page=20"
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10),
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "MatrixChatBridge-update-check",
                },
            ) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        LOGGER.warning("检查更新失败：GitHub 返回 HTTP %s", response.status)
                        return self._cached
                    releases = await response.json()
        except Exception as error:  # network trouble must never break notices
            LOGGER.warning("检查更新失败: %s", error)
            return self._cached
        best: ReleaseInfo | None = None
        for item in releases if isinstance(releases, list) else []:
            if not isinstance(item, dict) or item.get("draft"):
                continue
            if item.get("prerelease") and not self.include_prereleases:
                continue
            tag = str(item.get("tag_name", ""))
            if parse_version(tag) is None:
                continue
            if best is None or is_newer(tag, best.tag):
                best = ReleaseInfo(tag, str(item.get("html_url", "")), bool(item.get("prerelease")))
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
