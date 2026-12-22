"""Finds, unpacks and imports modules from ``module/``.

Each module is either ``module/<anything>.zip`` or a folder
``module/<anything>/`` with a ``module.yml`` at its top level::

    name: game                # unique; config_<name>.yml / data_<name>/
    version: 1.0.0-alpha.1
    api: 1                    # app.modapi.API_VERSION it was written for
    package: module_game      # the Python package inside the zip
    description: 跨服小游戏
    after: [MCserver]         # optional: load after these modules
    config_example: config_game.example.yml   # optional
    min_shell: 1.2.0-alpha.1  # optional: earliest shell version it was tested with
    requires: [MCserver]      # optional (2.12.0-beta.9+): see relations.py — requires / optional /
    optional: []              # replaces, shown on the website's module map

Zips are unpacked into ``module/.unpacked/`` on every load, so replacing a
zip and typing ``reload`` is enough to update a module.

A zip or folder whose name starts with ``--`` (e.g. ``module/--fake/``) is not
loaded: it is listed as "未启用" instead. Remove the ``--`` and ``reload`` to
enable it (shell 2.9.0+; the debugging module ``--fake`` ships that way).
"""
from __future__ import annotations

import importlib
import io
import logging
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any

from ..modapi import API_VERSION, ModuleError
from . import relations

LOGGER = logging.getLogger("matrix_bridge.modules")
MANIFEST = "module.yml"
UNPACKED = ".unpacked"
DISABLED_PREFIX = "--"
NAME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
PACKAGE_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
MAX_MODULE_BYTES = 64 * 1024 * 1024
MAX_MODULE_FILES = 4000
# Packages a module must never shadow.
RESERVED_PACKAGES = {"app", "tests", "nio", "websockets", "aiohttp", "yaml", "PIL"}


@dataclass(slots=True)
class ModuleSource:
    name: str
    version: str
    package: str
    description: str
    after: tuple[str, ...]
    origin: Path          # the zip or folder in module/
    root: Path            # folder holding module.yml and the package
    manifest: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.name} {self.version}"


def discover(module_dir: Path) -> tuple[list[ModuleSource], list[str]]:
    """Returns the usable modules (load order) and problems to report."""
    problems: list[str] = []
    if not module_dir.is_dir():
        return [], problems
    unpacked = module_dir / UNPACKED
    if unpacked.exists():
        shutil.rmtree(unpacked, ignore_errors=True)
    found: list[ModuleSource] = []
    for entry in sorted(module_dir.iterdir(), key=lambda item: item.name.casefold()):
        if entry.name.startswith(".") or entry.name.startswith(DISABLED_PREFIX):
            continue
        try:
            if entry.is_file() and entry.suffix.casefold() == ".zip":
                root = _unpack(entry, unpacked / entry.stem)
            elif entry.is_dir() and (entry / MANIFEST).is_file():
                root = entry
            else:
                continue
            found.append(_source(entry, root))
        except ModuleError as error:
            problems.append(f"{entry.name}：{error}")
    usable: list[ModuleSource] = []
    names: dict[str, ModuleSource] = {}
    packages: dict[str, ModuleSource] = {}
    for source in found:
        key = source.name.casefold()
        if key in names:
            problems.append(
                f"{source.origin.name}：模块名 {source.name} 与 {names[key].origin.name} 重复，已跳过"
            )
            continue
        if source.package in packages:
            problems.append(
                f"{source.origin.name}：Python 包 {source.package} 与 "
                f"{packages[source.package].origin.name} 重复，已跳过"
            )
            continue
        names[key] = source
        packages[source.package] = source
        usable.append(source)
    return _ordered(usable), problems


def disabled(module_dir: Path) -> list[dict[str, str]]:
    """Modules switched off by a leading ``--`` in their file or folder name:
    ``{"origin", "name", "version", "description"}`` (read without unpacking)."""
    result: list[dict[str, str]] = []
    if not module_dir.is_dir():
        return result
    for entry in sorted(module_dir.iterdir(), key=lambda item: item.name.casefold()):
        if not entry.name.startswith(DISABLED_PREFIX):
            continue
        manifest: dict[str, Any] = {}
        try:
            if entry.is_file() and entry.suffix.casefold() == ".zip":
                with zipfile.ZipFile(entry) as archive:
                    names = [n for n in archive.namelist() if n.rstrip("/").split("/")[-1] == MANIFEST]
                    if names:
                        manifest = read_manifest(archive.read(min(names, key=len)).decode("utf-8"))
            elif entry.is_dir() and (entry / MANIFEST).is_file():
                manifest = read_manifest((entry / MANIFEST).read_text(encoding="utf-8"))
            else:
                continue
        except (ModuleError, OSError, zipfile.BadZipFile, UnicodeDecodeError):
            manifest = {}
        result.append({"origin": entry.name, "name": str(manifest.get("name", "") or "?"),
                       "version": str(manifest.get("version", "") or "?"),
                       "description": str(manifest.get("description", "") or ""),
                       "relations": relations.from_manifest(manifest) if manifest else {}})
    return result


def _unpack(archive_path: Path, target: Path) -> Path:
    try:
        archive = zipfile.ZipFile(archive_path)
    except (zipfile.BadZipFile, OSError) as error:
        raise ModuleError(f"不是有效的 zip：{error}") from error
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        if len(entries) > MAX_MODULE_FILES:
            raise ModuleError("文件数量过多")
        if sum(info.file_size for info in entries) > MAX_MODULE_BYTES:
            raise ModuleError("解压后过大")
        paths = [_safe_path(info.filename) for info in entries]
        # Accept both "module.yml" at the top and one wrapping folder.
        strip = MANIFEST not in {path.as_posix() for path in paths} and len(
            {path.parts[0] for path in paths}
        ) == 1
        target.mkdir(parents=True, exist_ok=True)
        for info, path in zip(entries, paths):
            relative = PurePosixPath(*path.parts[1:]) if strip else path
            if not relative.parts:
                continue
            destination = target.joinpath(*relative.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(info))
    if not (target / MANIFEST).is_file():
        raise ModuleError(f"缺少 {MANIFEST}")
    return target


def _safe_path(name: str) -> PurePosixPath:
    if "\\" in name or ":" in name or name.startswith("/"):
        raise ModuleError(f"包含不安全的路径 {name!r}")
    path = PurePosixPath(name)
    if not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ModuleError(f"包含不安全的路径 {name!r}")
    return path


def read_manifest(text: str) -> dict[str, Any]:
    import yaml

    try:
        data = yaml.safe_load(io.StringIO(text)) or {}
    except yaml.YAMLError as error:
        raise ModuleError(f"{MANIFEST} 格式错误：{error}") from error
    if not isinstance(data, dict):
        raise ModuleError(f"{MANIFEST} 顶层必须是映射")
    return data


def _source(origin: Path, root: Path) -> ModuleSource:
    manifest = read_manifest((root / MANIFEST).read_text(encoding="utf-8"))
    name = str(manifest.get("name", "")).strip()
    package = str(manifest.get("package", "")).strip()
    version = str(manifest.get("version", "")).strip() or "0"
    api = manifest.get("api", API_VERSION)
    if not NAME_PATTERN.fullmatch(name):
        raise ModuleError("module.yml 的 name 只能用字母、数字和下划线（字母开头，最长 32）")
    if name.casefold() in {"console"}:
        raise ModuleError(f"模块名 {name} 已被外壳占用")
    if not PACKAGE_PATTERN.fullmatch(package) or package in RESERVED_PACKAGES:
        raise ModuleError(f"module.yml 的 package {package!r} 无效或与外壳冲突")
    if not (root / package / "__init__.py").is_file():
        raise ModuleError(f"找不到 Python 包 {package}/__init__.py")
    if not isinstance(api, int) or isinstance(api, bool):
        raise ModuleError("module.yml 的 api 必须是整数")
    if api > API_VERSION:
        raise ModuleError(
            f"需要模块接口版本 {api}，当前后台只支持到 {API_VERSION}；请先更新后台"
        )
    min_shell = str(manifest.get("min_shell", "") or "").strip()
    if min_shell:
        from .. import __version__
        from ..updates.versions import is_newer

        if is_newer(min_shell, __version__):
            raise ModuleError(
                f"需要后台外壳 {min_shell} 及以上（当前 {__version__}）；请先 update confirm 更新外壳"
            )
    after = manifest.get("after", []) or []
    if isinstance(after, str):
        after = [after]
    if not isinstance(after, list):
        raise ModuleError("module.yml 的 after 必须是列表")
    return ModuleSource(
        name=name,
        version=version,
        package=package,
        description=str(manifest.get("description", "") or ""),
        after=tuple(str(item) for item in after),
        origin=origin,
        root=root,
        manifest=manifest,
    )


def _ordered(sources: list[ModuleSource]) -> list[ModuleSource]:
    """Stable topological order on ``after``; unknown names are ignored."""
    by_name = {source.name.casefold(): source for source in sources}
    ordered: list[ModuleSource] = []
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(source: ModuleSource) -> None:
        key = source.name.casefold()
        if key in done or key in visiting:
            return
        visiting.add(key)
        for dependency in source.after:
            other = by_name.get(dependency.casefold())
            if other is not None:
                visit(other)
        visiting.discard(key)
        done.add(key)
        ordered.append(source)

    for source in sources:
        visit(source)
    return ordered


def import_package(source: ModuleSource) -> ModuleType:
    """Imports (or re-imports after ``reload``) the module's package."""
    unload_package(source.package)
    root = str(source.root)
    if root not in sys.path:
        sys.path.insert(0, root)
    importlib.invalidate_caches()
    try:
        return importlib.import_module(source.package)
    except Exception as error:
        raise ModuleError(f"导入 {source.package} 失败：{type(error).__name__}: {error}") from error


def unload_package(package: str) -> None:
    for name in list(sys.modules):
        if name == package or name.startswith(package + "."):
            del sys.modules[name]


def forget_paths(sources: list[ModuleSource]) -> None:
    for source in sources:
        unload_package(source.package)
        root = str(source.root)
        while root in sys.path:
            sys.path.remove(root)
