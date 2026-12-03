"""Downloads a backend release from GitHub and installs it in place.

``update check`` shows what is available; ``update confirm`` downloads the
backend zip, verifies its SHA-256 against GitHub's digest, backs up the files
it replaces into ``.update/`` and asks the launcher to restart. ``config.yml``,
``DataAndConfig/``, ``data/``, ``.venv/`` and ``module/`` are never touched:
modules are released and updated on their own (``module update``, see
modupdate.py), so a shell update leaves the installed modules exactly as they
are. ``start.bat`` / ``start.sh`` are
written as ``*.new`` because the running launcher is still reading them; the
launcher swaps them in when it restarts.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

import aiohttp

from ..network import RetryOtherRoute, RouteSessions, read_limited
from .releases import RATE_LIMIT_STATUSES, ReleaseInfo, UpdateChecker, is_newer

LOGGER = logging.getLogger("matrix_bridge.update")
RESTART_EXIT_CODE = 75  # start.bat / start.sh restart the backend on this code
LAUNCHER_ENV = "MATRIX_BRIDGE_LAUNCHER"
BACKEND_ASSET_PREFIX = "matrix-chat-bridge-backend-"
PLUGIN_ASSET_PREFIX = "matrix-chat-bridge-"
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
MAX_UNPACKED_BYTES = 100 * 1024 * 1024
MAX_FILES = 2000
PROTECTED = {"config.yml", "data", ".venv", ".update", "logs", ".env", "DataAndConfig", "module"}
LAUNCHERS = {"start.bat", "start.sh"}
_VERSION_LINE = re.compile(r'__version__\s*=\s*"([^"]+)"')


class UpdateError(Exception):
    """Shown to the operator as-is."""


def backend_root() -> Path:
    return Path(__file__).resolve().parents[2]  # app/<package>/<file>.py -> backend/


def plugin_jar_url(release: ReleaseInfo) -> str:
    asset = next(
        (
            a for a in release.assets
            if a.name.startswith(PLUGIN_ASSET_PREFIX)
            and not a.name.startswith(BACKEND_ASSET_PREFIX)
            and a.name.endswith(".jar")
        ),
        None,
    )
    return asset.url if asset is not None else release.url


def read_release_zip(data: bytes) -> dict[str, bytes]:
    """Returns {relative path: content}, without the zip's top folder."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as error:
        raise UpdateError("下载的文件不是有效的 zip") from error
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        if not entries or len(entries) > MAX_FILES:
            raise UpdateError(f"更新包文件数量异常（{len(entries)}）")
        if sum(info.file_size for info in entries) > MAX_UNPACKED_BYTES:
            raise UpdateError("更新包解压后过大")
        paths = [_safe_path(info.filename) for info in entries]
        tops = {path.parts[0] for path in paths}
        strip = (
            len(tops) == 1
            and all(len(path.parts) > 1 for path in paths)
            and next(iter(tops)) != "app"
        )
        files: dict[str, bytes] = {}
        for info, path in zip(entries, paths):
            relative = PurePosixPath(*path.parts[1:]) if strip else path
            if relative.parts[0] in PROTECTED:
                continue
            files[relative.as_posix()] = archive.read(info)
    for required in ("app/__init__.py", "app/__main__.py", "requirements.txt"):
        if required not in files:
            raise UpdateError(f"更新包缺少 {required}，不是机器人后台的发布包")
    return files


def _safe_path(name: str) -> PurePosixPath:
    if "\\" in name or ":" in name or name.startswith("/"):
        raise UpdateError(f"更新包包含不安全的路径: {name!r}")
    path = PurePosixPath(name)
    if not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise UpdateError(f"更新包包含不安全的路径: {name!r}")
    return path


def release_version(files: dict[str, bytes]) -> str:
    match = _VERSION_LINE.search(files["app/__init__.py"].decode("utf-8", "replace"))
    if match is None:
        raise UpdateError("无法从更新包读取版本号")
    return match.group(1)


@dataclass
class InstallResult:
    version: str
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    staged_launchers: list[str] = field(default_factory=list)
    backup_dir: Path | None = None
    requirements_changed: bool = False


def install(root: Path, files: dict[str, bytes], current_version: str) -> InstallResult:
    """Writes ``files`` into ``root``; replaced files are backed up first."""
    result = InstallResult(release_version(files))
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = root / ".update" / f"backup-{current_version}-{stamp}"

    def back_up(relative: str) -> None:
        source = root / relative
        target = backup / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        result.backup_dir = backup

    for relative, content in sorted(files.items()):
        if relative.split("/", 1)[0] in PROTECTED:
            continue  # e.g. module/: modules are updated on their own
        target = root / relative
        if target.is_file() and target.read_bytes() == content:
            continue
        if relative in LAUNCHERS:
            # The running launcher reads its own file line by line, so it
            # swaps the new copy in itself after this process exits.
            if target.exists():
                staged = target.with_name(target.name + ".new")
                _write(staged, content, executable=relative.endswith(".sh"))
                result.staged_launchers.append(relative)
                continue
        if relative == "requirements.txt":
            result.requirements_changed = True
        if target.is_file():
            back_up(relative)
        _write(target, content, executable=relative.endswith(".sh"))
        result.changed.append(relative)

    # Modules dropped by the new release would otherwise linger and could
    # shadow nothing useful; move them into the backup.
    app_dir = root / "app"
    for path in sorted(app_dir.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or relative in files:
            continue
        back_up(relative)
        path.unlink()
        result.removed.append(relative)
    return result


def _write(path: Path, content: bytes, executable: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-update")
    temporary.write_bytes(content)
    if executable:
        temporary.chmod(0o755)
    os.replace(temporary, path)


class SelfUpdater:
    def __init__(
        self,
        checker: UpdateChecker,
        sessions: RouteSessions,
        current_version: str,
        root: Path | None = None,
    ):
        self.checker = checker
        self.sessions = sessions
        self.current_version = current_version
        self.root = root or backend_root()
        self._lock = asyncio.Lock()

    @staticmethod
    def restart_supported() -> tuple[bool, str]:
        if Path("/.dockerenv").exists():
            return False, "Docker 部署请拉取新镜像后重建容器，不支持在容器内自动更新"
        if not os.environ.get(LAUNCHER_ENV):
            return True, "未通过 start.bat / start.sh 启动，更新后需要手动重启"
        return True, ""

    async def check(self) -> tuple[ReleaseInfo | None, list[str]]:
        release = await self.checker.latest(force=True)
        if release is None:
            return None, ["检查更新失败或暂无发布（详见上方日志）。"]
        lines = [f"当前后台版本：{self.current_version}；GitHub 最新：{release.tag}"
                 + ("（预发布）" if release.prerelease else "")]
        if not is_newer(release.tag, self.current_version):
            lines.append("机器人后台已是最新版本。")
            return release, lines
        asset = release.asset(BACKEND_ASSET_PREFIX, ".zip")
        if asset is None:
            lines.append(f"新版本 {release.tag} 没有后台 zip，无法自动更新：{release.url}")
            return release, lines
        lines.append(f"更新包：{asset.name}（{asset.size / 1024:.0f} KB）")
        lines.append(f"发布说明：{release.url}")
        supported, note = self.restart_supported()
        if supported:
            lines.append("输入 update confirm 下载并安装，完成后自动重启。")
        if note:
            lines.append(note)
        return release, lines

    async def install_latest(self) -> InstallResult | None:
        """Installs the newest release; None when already up to date."""
        if self._lock.locked():
            raise UpdateError("已有更新正在进行")
        async with self._lock:
            supported, note = self.restart_supported()
            if not supported:
                raise UpdateError(note)
            release = await self.checker.latest(force=True)
            if release is None:
                raise UpdateError("无法获取最新版本信息")
            if not is_newer(release.tag, self.current_version):
                return None
            asset = release.asset(BACKEND_ASSET_PREFIX, ".zip")
            if asset is None:
                raise UpdateError(f"{release.tag} 没有后台 zip")
            LOGGER.info("正在下载 %s ……", asset.name)
            data = await self._download(asset.url)
            if asset.size and len(data) != asset.size:
                raise UpdateError(f"下载大小不符（{len(data)} ≠ {asset.size}）")
            if asset.digest.startswith("sha256:"):
                actual = hashlib.sha256(data).hexdigest()
                if actual != asset.digest.removeprefix("sha256:").lower():
                    raise UpdateError("SHA-256 校验失败，已放弃更新")
                LOGGER.info("SHA-256 校验通过")
            else:
                LOGGER.warning("GitHub 没有提供该文件的 SHA-256，仅校验了大小")
            files = read_release_zip(data)
            version = release_version(files)
            if version != release.version:
                raise UpdateError(f"更新包版本 {version} 与发布标签 {release.tag} 不一致")
            return await asyncio.to_thread(install, self.root, files, self.current_version)

    async def _download(self, url: str) -> bytes:
        return await download(self.sessions, url, MAX_DOWNLOAD_BYTES)


async def download(sessions: RouteSessions, url: str, limit: int) -> bytes:
    """Downloads a release asset over the selected routes; a rate-limited
    route (403 / 429) falls through to the next one."""
    async def fetch(session: aiohttp.ClientSession) -> bytes:
        async with session.get(url, allow_redirects=True) as response:
            if response.status in RATE_LIMIT_STATUSES:
                raise RetryOtherRoute(f"下载失败：HTTP {response.status}")
            if response.status != 200:
                raise UpdateError(f"下载失败：HTTP {response.status}")
            if response.content_length and response.content_length > limit:
                raise UpdateError("更新包过大")
            data = await read_limited(response, limit)
            if data is None:
                raise UpdateError("更新包过大")
            return data

    try:
        return await sessions.request(fetch)
    except UpdateError:
        raise
    except Exception as error:
        raise UpdateError(f"下载失败：{error or type(error).__name__}") from error
