"""Module releases: ``module check`` / ``module update`` / ``module install``.

Every module is released on its own in the same GitHub repository as the
shell, under the tag ``module-<Name>-v<version>`` with one asset
``module_<Name>.zip``. A module that did not change is not released again.
The release notes carry the earliest shell version the module was tested
with, as a line ``通过测试的最早外壳版本：<version>`` (the module.yml inside
the zip repeats it as ``min_shell``); an update that needs a newer shell is
refused until the shell itself is updated.

Every module release body also contains the word ``bridgemodule``
(``RELEASE_MARKER``): GitHub's release search is full-text, so
``releases?q=bridgemodule`` lists exactly the module releases. Shell release
notes link to that page with the word URL-encoded (``bridge%6Dodule``) so
they do not match it themselves.

Installing writes ``module/module_<Name>.zip``; the zip it replaces is moved
to ``module/.backup/``. Folders in ``module/`` (a developer's unpacked copy)
are never overwritten.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import re
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from ..modules.loader import MANIFEST, NAME_PATTERN, read_manifest
from .releases import (
    ReleaseAsset,
    ReleaseInfo,
    fetch_github_json,
    is_newer,
    parse_version,
    release_info,
)

if TYPE_CHECKING:
    from ..network import RouteSessions

LOGGER = logging.getLogger("matrix_bridge.modules")
MODULE_TAG = re.compile(r"module-([A-Za-z][A-Za-z0-9_]{0,31})-v(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)")
MIN_SHELL_LINE = re.compile(
    r"(?:通过测试的最早外壳版本|最低外壳版本|Minimum shell)\s*[:：]\s*v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)"
)
MAX_MODULE_DOWNLOAD = 64 * 1024 * 1024
CATALOG_TTL_SECONDS = 600
RELEASE_MARKER = "bridgemodule"
BACKUP_DIR = ".backup"


class ModuleUpdateError(Exception):
    """Shown to the operator as-is."""


@dataclass(frozen=True, slots=True)
class ModuleRelease:
    name: str
    version: str
    release: ReleaseInfo
    min_shell: str

    @property
    def asset(self) -> ReleaseAsset | None:
        wanted = f"module_{self.name}.zip".casefold()
        return next((a for a in self.release.assets if a.name.casefold() == wanted), None)


@dataclass(frozen=True, slots=True)
class InstalledModule:
    name: str
    version: str
    origin: Path
    folder: bool
    min_shell: str = ""
    split: Any = None       # 2.12.0-beta.14: module.yml "split" (see ModuleUpdater.install)


@dataclass
class CheckResult:
    lines: list[str] = field(default_factory=list)
    updatable: list[str] = field(default_factory=list)


def min_shell_from_notes(notes: str) -> str:
    match = MIN_SHELL_LINE.search(notes or "")
    return match.group(1) if match else ""


def _zip_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    names = [n for n in archive.namelist() if not n.endswith("/")]
    if MANIFEST in names:
        path = MANIFEST
    else:
        tops = {PurePosixPath(n).parts[0] for n in names}
        candidate = f"{next(iter(tops))}/{MANIFEST}" if len(tops) == 1 else ""
        if candidate not in names:
            raise ModuleUpdateError(f"zip 中没有 {MANIFEST}")
        path = candidate
    return read_manifest(archive.read(path).decode("utf-8"))


def manifest_from_bytes(data: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _zip_manifest(archive)
    except zipfile.BadZipFile as error:
        raise ModuleUpdateError("下载的文件不是有效的 zip") from error


def installed_modules(module_dir: Path) -> list[InstalledModule]:
    """What is in ``module/`` — read without unpacking, so it is safe while
    the modules are running."""
    found: list[InstalledModule] = []
    if not module_dir.is_dir():
        return found
    for entry in sorted(module_dir.iterdir(), key=lambda item: item.name.casefold()):
        if entry.name.startswith(".") or entry.name.startswith("--"):   # "--name": switched off, never updated
            continue
        try:
            if entry.is_file() and entry.suffix.casefold() == ".zip":
                with zipfile.ZipFile(entry) as archive:
                    manifest = _zip_manifest(archive)
                folder = False
            elif entry.is_dir() and (entry / MANIFEST).is_file():
                manifest = read_manifest((entry / MANIFEST).read_text(encoding="utf-8"))
                folder = True
            else:
                continue
        except Exception:  # broken zips are reported by the module loader
            continue
        name = str(manifest.get("name", "")).strip()
        if not NAME_PATTERN.fullmatch(name):
            continue
        found.append(InstalledModule(
            name, str(manifest.get("version", "") or "0"), entry, folder,
            str(manifest.get("min_shell", "") or ""), manifest.get("split"),
        ))
    return found


def shell_too_old(min_shell: str, shell_version: str) -> bool:
    return bool(min_shell) and parse_version(min_shell) is not None and is_newer(min_shell, shell_version)


class ModuleUpdater:
    def __init__(
        self,
        repository: str,
        include_prereleases: bool,
        sessions: "RouteSessions | None",
        module_dir: Path,
        shell_version: str,
    ):
        self.repository = repository
        self.include_prereleases = include_prereleases
        self.sessions = sessions
        self.module_dir = module_dir
        self.shell_version = shell_version
        self._catalog: dict[str, ModuleRelease] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()
        self.notified: set[str] = set()
        self.last_split: list[tuple[str, str, str]] = []

    @property
    def releases_url(self) -> str:
        return f"https://github.com/{self.repository}/releases?q={RELEASE_MARKER}&expanded=true"

    async def catalog(self, force: bool = False) -> dict[str, ModuleRelease]:
        """Newest release of every module, keyed by casefolded name."""
        if not force and self._fetched_at and time.monotonic() - self._fetched_at < CATALOG_TTL_SECONDS:
            return self._catalog
        best: dict[str, ModuleRelease] = {}
        for page in (1, 2):
            url = f"https://api.github.com/repos/{self.repository}/releases?per_page=100&page={page}"
            items = await fetch_github_json(url, self.sessions)
            if not isinstance(items, list):
                break
            for item in items:
                if not isinstance(item, dict) or item.get("draft"):
                    continue
                if item.get("prerelease") and not self.include_prereleases:
                    continue
                match = MODULE_TAG.fullmatch(str(item.get("tag_name", "")))
                if match is None:
                    continue
                name, version = match.groups()
                key = name.casefold()
                if key in best and not is_newer(version, best[key].version):
                    continue
                info = release_info(item)
                best[key] = ModuleRelease(name, version, info, min_shell_from_notes(info.notes))
            if len(items) < 100:
                break
        self._catalog = best
        self._fetched_at = time.monotonic()
        return best

    async def check(self, force: bool = True) -> CheckResult:
        result = CheckResult()
        catalog = await self.catalog(force=force)
        installed = installed_modules(self.module_dir)
        installed_keys = {m.name.casefold() for m in installed}
        for module in installed:
            available = catalog.get(module.name.casefold())
            if available is None:
                result.lines.append(f"  {module.name} {module.version}：GitHub 上没有它的独立发布")
                continue
            if not is_newer(available.version, module.version):
                result.lines.append(f"  {module.name} {module.version}：已是最新")
                continue
            note = ""
            if shell_too_old(available.min_shell, self.shell_version):
                note = f"（需要外壳 {available.min_shell} 及以上，请先 update confirm）"
            elif module.folder:
                note = "（文件夹形式安装，需手动替换）"
            else:
                result.updatable.append(module.name)
            result.lines.append(
                f"  {module.name} {module.version} → {available.version}{note}  {available.release.url}"
            )
        for key, available in sorted(catalog.items()):
            if key not in installed_keys:
                result.lines.append(
                    f"  {available.name} {available.version}：未安装（module install {available.name}）"
                )
        if not result.lines:
            result.lines.append("  GitHub 上还没有模块发布。")
        return result

    async def install(self, name: str, *, allow_new: bool) -> tuple[str, str, str]:
        """Downloads and installs one module. Returns (name, old version or
        "", new version); raises ModuleUpdateError.

        2.12.0-beta.14: a module.yml may say ``split: {before: <version>, modules: [..]}`` – features that
        versions before ``before`` had built in now live in those modules. Updating from such a version also
        installs the ones not installed yet, so nothing disappears; ``last_split`` then lists what happened
        (``(name, version or "", error or "")``), a failure there does not undo the update."""
        if self._lock.locked():
            raise ModuleUpdateError("已有模块正在更新")
        async with self._lock:
            self.last_split = []
            result = await self._install(name, allow_new=allow_new)
            if result[1]:
                await self._install_split(result[0], result[1])
            return result

    async def _install_split(self, name: str, old_version: str) -> None:
        module = next((m for m in installed_modules(self.module_dir) if m.name.casefold() == name.casefold()), None)
        split = (module.split if module is not None else None) or {}
        if not isinstance(split, dict) or not is_newer(str(split.get("before", "")), old_version):
            return
        installed = {m.name.casefold() for m in installed_modules(self.module_dir)}
        for extra in split.get("modules") or []:
            extra = str(extra)
            if not NAME_PATTERN.fullmatch(extra) or extra.casefold() in installed:
                continue
            try:
                added = await self._install(extra, allow_new=True, force=False)
            except ModuleUpdateError as error:
                LOGGER.warning("%s 的部分功能拆分到了 module_%s，但自动安装失败：%s（之后可以 module install %s）",
                               name, extra, error, extra)
                self.last_split.append((extra, "", str(error)))
                continue
            LOGGER.info("%s %s 之前的功能拆分到了 module_%s：已自动安装 %s", name, split.get("before"), extra, added[2])
            self.last_split.append((added[0], added[2], ""))

    async def _install(self, name: str, *, allow_new: bool, force: bool = True) -> tuple[str, str, str]:
        if True:
            catalog = await self.catalog(force=force)
            available = catalog.get(name.casefold())
            if available is None:
                raise ModuleUpdateError(f"GitHub 上没有模块 {name} 的发布（{self.releases_url}）")
            current = next(
                (m for m in installed_modules(self.module_dir) if m.name.casefold() == name.casefold()),
                None,
            )
            if current is None and not allow_new:
                raise ModuleUpdateError(f"没有安装模块 {available.name}；安装请用 module install {available.name}")
            if current is not None and current.folder:
                raise ModuleUpdateError(
                    f"{current.origin.name} 是文件夹形式的模块（开发用），不会自动覆盖；请手动替换"
                )
            if current is not None and not is_newer(available.version, current.version):
                raise ModuleUpdateError(f"{available.name} {current.version} 已是最新")
            if shell_too_old(available.min_shell, self.shell_version):
                raise ModuleUpdateError(
                    f"{available.name} {available.version} 需要外壳 {available.min_shell} 及以上"
                    f"（当前 {self.shell_version}），请先 update confirm"
                )
            asset = available.asset
            if asset is None:
                raise ModuleUpdateError(f"{available.release.tag} 没有 module_{available.name}.zip")
            data = await self._download(asset)
            manifest = manifest_from_bytes(data)
            if str(manifest.get("name", "")).casefold() != available.name.casefold():
                raise ModuleUpdateError(f"zip 里的模块名 {manifest.get('name')!r} 与发布不一致")
            if str(manifest.get("version", "")) != available.version:
                raise ModuleUpdateError(
                    f"zip 里的版本 {manifest.get('version')!r} 与发布标签 {available.release.tag} 不一致"
                )
            min_shell = str(manifest.get("min_shell", "") or "")
            if shell_too_old(min_shell, self.shell_version):
                raise ModuleUpdateError(f"{available.name} {available.version} 需要外壳 {min_shell} 及以上")
            await asyncio.to_thread(self._write, available, current, data)
            return available.name, current.version if current else "", available.version

    async def _download(self, asset: ReleaseAsset) -> bytes:
        from .shell import UpdateError, download

        if self.sessions is None:
            raise ModuleUpdateError("没有可用的网络会话")
        LOGGER.info("正在下载 %s ……", asset.name)
        try:
            data = await download(self.sessions, asset.url, MAX_MODULE_DOWNLOAD)
        except UpdateError as error:
            raise ModuleUpdateError(str(error)) from error
        if asset.size and len(data) != asset.size:
            raise ModuleUpdateError(f"下载大小不符（{len(data)} ≠ {asset.size}）")
        if asset.digest.startswith("sha256:"):
            if hashlib.sha256(data).hexdigest() != asset.digest.removeprefix("sha256:").lower():
                raise ModuleUpdateError("SHA-256 校验失败，已放弃")
        return data

    def _write(self, available: ModuleRelease, current: InstalledModule | None, data: bytes) -> None:
        self.module_dir.mkdir(parents=True, exist_ok=True)
        target = self.module_dir / f"module_{available.name}.zip"
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = self.module_dir / BACKUP_DIR
        temporary = target.with_name(target.name + ".tmp-update")
        temporary.write_bytes(data)
        for old in {current.origin if current else None, target if target.exists() else None} - {None}:
            assert old is not None
            backup_dir.mkdir(exist_ok=True)
            version = current.version if current else "old"
            os.replace(old, backup_dir / f"{old.stem}-{version}-{stamp}{old.suffix}")
        os.replace(temporary, target)
        LOGGER.info(
            "已安装 %s %s → %s%s", available.name, available.version, target,
            f"；旧版本备份在 {backup_dir}" if current else "",
        )
