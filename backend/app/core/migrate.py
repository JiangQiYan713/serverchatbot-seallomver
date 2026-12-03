"""``migrate dataandconfig confirm``: converts the 0.x layout (one
``config.yml`` + ``data/``) into ``DataAndConfig/``.

The new layout is built in ``DataAndConfig.migrating/`` first; only when that
succeeded are ``config.yml`` and ``data/`` moved into
``.update/migrate-<time>/`` (the backup) and the new folder renamed. Any
failure leaves the old layout exactly as it was.
"""
from __future__ import annotations

import gc
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config.settings import load_yaml
from .layout import CONSOLE_CONFIG, DATA_AND_CONFIG, LEGACY_DATA, Layout

CONSOLE_MATRIX_KEYS = (
    "homeserver", "user_id", "password", "password_file", "room_id",
    "relay_group", "admin_power_level",
)
MC_MATRIX_KEYS = ("rooms", "max_message_length")
CONSOLE_SECTIONS = ("websocket", "network", "update_check")
MC_SECTIONS = (
    "binding", "formatting", "health", "notifications", "avatar", "reconnect_guard",
    "unbound_players",
)
DROPPED_SECTIONS = ("storage",)  # paths are fixed in the new layout
CONSOLE_TABLES_CLEARED = (
    "servers", "server_admin_audit", "bindings", "player_avatars", "reconnect_mutes",
)
MC_TABLES_CLEARED = ("matrix_admins", "matrix_admin_audit")
HEADER = (
    "# 由 migrate dataandconfig 从旧版 config.yml 自动生成（{time}）。\n"
    "# 带完整注释的模板：{example}\n"
)


class MigrationError(Exception):
    pass


def describe_plan(layout: Layout) -> list[str]:
    if layout.split:
        return ["已经是 DataAndConfig 布局，无需迁移。"]
    if not layout.legacy_config.is_file():
        return [
            f"找不到 {layout.legacy_config}；使用环境变量（Docker）部署时无需迁移，"
            "或参考 config_console.example.yml 手动创建 DataAndConfig/config_console.yml。"
        ]
    database, avatars = _legacy_paths(layout, load_yaml(layout.legacy_config))
    return [
        "migrate dataandconfig confirm 将会：",
        f"  1. 停止机器人，把 {layout.legacy_config.name} 和 {LEGACY_DATA}/ 移到 .update/migrate-<时间>/ 作为备份；",
        f"  2. 拆分配置：Matrix 账号/主房间/路由组/监听地址/线路/更新 → {DATA_AND_CONFIG}/{CONSOLE_CONFIG}；",
        f"     房间分流/绑定/健康通知/头像/重连保护 → {DATA_AND_CONFIG}/config_MCserver.yml；",
        f"  3. 拆分数据：{database} → data_console/bridge.db（登录会话、管理员）",
        "     与 data_MCserver/mcid_bind.db（服务器登记、绑定、头像记录、重连保护）；",
        f"     {avatars} → data_MCserver/avatar/；data/<模块>/ → data_<模块>/；",
        "  4. 以新布局重新启动。任何一步失败都会恢复原状。",
        "确认请输入：migrate dataandconfig confirm",
    ]


def _legacy_paths(layout: Layout, raw: dict[str, Any]) -> tuple[Path, Path]:
    base = layout.legacy_config.resolve().parent

    def resolve(section: str, key: str, default: str) -> Path:
        value = raw.get(section, {}) if isinstance(raw.get(section), dict) else {}
        path = Path(str(value.get(key) or default))
        return path if path.is_absolute() else base / path

    return resolve("storage", "database", "data/bridge.db"), resolve("avatar", "directory", "data/avatars")


def split_config(raw: dict[str, Any], base: Path) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Returns (console, MCserver, notes)."""
    notes: list[str] = []
    console: dict[str, Any] = {}
    module: dict[str, Any] = {}
    matrix = raw.get("matrix") if isinstance(raw.get("matrix"), dict) else {}
    console["matrix"] = {key: matrix[key] for key in CONSOLE_MATRIX_KEYS if key in matrix}
    password_file = console["matrix"].get("password_file")
    if password_file and not Path(str(password_file)).is_absolute():
        # Relative paths used to start at backend/; now they start at DataAndConfig/.
        console["matrix"]["password_file"] = str((base / str(password_file)).resolve())
        notes.append(f"matrix.password_file 已改为绝对路径 {console['matrix']['password_file']}")
    module_matrix = {key: matrix[key] for key in MC_MATRIX_KEYS if key in matrix}
    if module_matrix:
        module["matrix"] = module_matrix
    for key in matrix:
        if key not in CONSOLE_MATRIX_KEYS and key not in MC_MATRIX_KEYS:
            console["matrix"][key] = matrix[key]
            notes.append(f"未知配置 matrix.{key} 已保留在 config_console.yml")
    for section in CONSOLE_SECTIONS:
        if section in raw:
            console[section] = raw[section]
    for section in MC_SECTIONS:
        if section in raw:
            module[section] = raw[section]
    if isinstance(module.get("avatar"), dict):
        module["avatar"] = dict(module["avatar"])
        module["avatar"]["directory"] = "avatar"
    for key, value in raw.items():
        if key in ("matrix", *CONSOLE_SECTIONS, *MC_SECTIONS):
            continue
        if key in DROPPED_SECTIONS:
            notes.append(f"{key} 段已不再需要（数据库位置在新布局中固定）")
            continue
        console[key] = value
        notes.append(f"未知配置段 {key} 已保留在 config_console.yml")
    return console, module, notes


def _dump(path: Path, data: dict[str, Any], example: str, stamp: str) -> None:
    import yaml

    text = HEADER.format(time=stamp, example=example) + "\n" + yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, default_flow_style=False
    )
    path.write_text(text, encoding="utf-8")


def _copy_database(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    # "with sqlite3.connect(...)" only commits; it does not close. An open
    # handle on the source keeps Windows from moving data/ afterwards.
    with closing(sqlite3.connect(source)) as origin, closing(sqlite3.connect(target)) as copy:
        origin.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")


def _rename(source: Path, destination: Path) -> None:
    """A plain rename, never shutil.move's copy-then-delete fallback, so a
    locked file leaves the original untouched. Windows may hold a file for a
    moment (antivirus, indexer), so retry briefly."""
    for attempt in range(10):
        try:
            source.rename(destination)
            return
        except PermissionError:
            if attempt == 9:
                raise
            gc.collect()
            time.sleep(0.5)


def _prune(path: Path, tables: tuple[str, ...], statements: tuple[str, ...]) -> None:
    connection = sqlite3.connect(path)
    try:
        existing = {
            row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        connection.execute("PRAGMA foreign_keys=OFF")
        for table in tables:
            if table in existing:
                connection.execute(f"DELETE FROM {table}")
        for statement in statements:
            table = statement.split("FROM ", 1)[1].split()[0]
            if table in existing:
                connection.execute(statement)
        connection.commit()
        connection.execute("VACUUM")
    finally:
        connection.close()


def _relocate_avatars(database: Path, new_dir: Path) -> None:
    connection = sqlite3.connect(database)
    try:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_avatars'"
        ).fetchone()
        if not exists:
            return
        rows = connection.execute(
            "SELECT player_id, local_path FROM player_avatars WHERE local_path IS NOT NULL AND local_path <> ''"
        ).fetchall()
        for player_id, local_path in rows:
            connection.execute(
                "UPDATE player_avatars SET local_path = ? WHERE player_id = ?",
                (str(new_dir / Path(str(local_path)).name), player_id),
            )
        connection.commit()
    finally:
        connection.close()


def migrate(layout: Layout) -> list[str]:
    if layout.split:
        raise MigrationError("已经是 DataAndConfig 布局")
    config_path = layout.legacy_config
    if not config_path.is_file():
        raise MigrationError(f"找不到 {config_path}")
    root = layout.root
    target = root / DATA_AND_CONFIG
    if target.exists() and any(target.iterdir()):
        raise MigrationError(f"{target} 已存在且不为空；请先移走它")
    staging = root / (DATA_AND_CONFIG + ".migrating")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = root / ".update" / f"migrate-{stamp}"
    raw = load_yaml(config_path)
    database, avatars = _legacy_paths(layout, raw)
    legacy_data = root / LEGACY_DATA
    lines: list[str] = []
    if staging.exists():
        shutil.rmtree(staging)
    try:
        staging.mkdir(parents=True)
        console, module, notes = split_config(raw, config_path.resolve().parent)
        human_stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _dump(staging / CONSOLE_CONFIG, console, "config_console.example.yml（后台根目录）", human_stamp)
        _dump(
            staging / "config_MCserver.yml", module,
            "module/module_MCserver.zip 内的 config_MCserver.example.yml", human_stamp,
        )
        if database.is_file():
            console_db = staging / "data_console" / "bridge.db"
            module_db = staging / "data_MCserver" / "mcid_bind.db"
            _copy_database(database, console_db)
            _copy_database(database, module_db)
            _prune(console_db, CONSOLE_TABLES_CLEARED, (
                "DELETE FROM settings WHERE key NOT LIKE 'matrix\\_%' ESCAPE '\\'",
                "DELETE FROM processed_events WHERE source <> 'matrix'",
            ))
            _prune(module_db, MC_TABLES_CLEARED, (
                "DELETE FROM settings WHERE key LIKE 'matrix\\_%' ESCAPE '\\'",
                "DELETE FROM processed_events WHERE source = 'matrix'",
            ))
            _relocate_avatars(module_db, (target / "data_MCserver" / "avatar").resolve())
            lines.append(f"数据库已拆分：{database.name} → data_console/bridge.db + data_MCserver/mcid_bind.db")
        else:
            lines.append(f"未找到数据库 {database}，跳过（首次启动会创建新的）")
        if avatars.is_dir():
            shutil.copytree(avatars, staging / "data_MCserver" / "avatar")
            lines.append(f"头像缓存已复制到 data_MCserver/avatar/（{sum(1 for _ in avatars.iterdir())} 个文件）")
        # Other modules' data (data/<name>/) and configs (config_<name>.yml).
        if legacy_data.is_dir():
            for child in sorted(legacy_data.iterdir()):
                if child.is_dir() and child.resolve() != avatars.resolve():
                    shutil.copytree(child, staging / f"data_{child.name}")
                    lines.append(f"模块数据 data/{child.name}/ → data_{child.name}/")
        for extra in sorted(root.glob("config_*.yml")):
            if extra.name in {CONSOLE_CONFIG}:
                continue
            shutil.copyfile(extra, staging / extra.name)
            lines.append(f"模块配置 {extra.name} → {DATA_AND_CONFIG}/{extra.name}")
        try:
            (staging / CONSOLE_CONFIG).chmod(0o600)
        except OSError:
            pass
    except Exception as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise MigrationError(f"{type(error).__name__}: {error}") from error

    gc.collect()  # drop any unreferenced sqlite handles before moving files
    moved: list[tuple[Path, Path]] = []
    try:
        backup.mkdir(parents=True, exist_ok=True)
        to_move = [config_path]
        if legacy_data.is_dir():
            to_move.append(legacy_data)
        to_move.extend(path for path in sorted(root.glob("config_*.yml")) if path.name != CONSOLE_CONFIG)
        for path in to_move:
            destination = backup / path.name
            _rename(path, destination)
            moved.append((path, destination))
        if target.exists():
            target.rmdir()
        _rename(staging, target)
    except Exception as error:
        for original, destination in reversed(moved):
            try:
                _rename(destination, original)
            except Exception:
                pass
        shutil.rmtree(staging, ignore_errors=True)
        raise MigrationError(f"移动文件失败（已恢复）：{type(error).__name__}: {error}") from error

    outside = [path for path in (database, avatars) if path.exists() and legacy_data not in path.parents]
    lines.insert(0, f"旧的 {config_path.name} 和 data/ 已备份到 {backup}")
    for path in outside:
        lines.append(f"注意：{path} 不在 data/ 下，已复制但原文件保留，确认无误后可自行删除")
    lines.extend(f"注意：{note}" for note in notes)
    lines.append(f"新配置：{target / CONSOLE_CONFIG}、{target / 'config_MCserver.yml'}")
    return lines
