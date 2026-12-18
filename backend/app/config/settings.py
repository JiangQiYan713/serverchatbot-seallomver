from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOM_KINDS = ("chat", "join_quit", "death", "advancement", "server_status")
# Internal room ID (!opaque:server) or room alias (#name:server).
ROOM_ID_PATTERN = re.compile(r"[!#][^\s:]+:\S+")
MATRIX_USER_PATTERN = re.compile(r"@[^\s:]+:\S+")


def _secret(name: str, default: str = "") -> str:
    direct = os.getenv(name)
    if direct is not None:
        return direct
    secret_file = os.getenv(f"{name}_FILE")
    if secret_file:
        return Path(secret_file).read_text(encoding="utf-8").rstrip("\r\n")
    return default


def _positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _boolean(name: str, default: bool) -> bool:
    value = os.getenv(name, "true" if default else "false").strip().casefold()
    if value in {"true", "1", "yes", "on"}:
        return True
    if value in {"false", "0", "no", "off"}:
        return False
    raise ValueError(f"{name} must be true or false")


@dataclass(frozen=True, slots=True)
class Settings:
    matrix_url: str
    matrix_id: str
    matrix_password: str
    room_id: str
    ws_host: str
    ws_port: int
    database_path: Path
    max_matrix_message_length: int
    bind_token_ttl_seconds: int
    unbound_reminder_cooldown_seconds: int
    matrix_relay_group: str
    binding_mode: str
    admin_power_level: int
    avatar_enabled: bool = True
    avatar_display_mode: str = "text"
    avatar_directory: Path = Path("/data/avatars")
    avatar_lookup_timeout_seconds: int = 8
    reconnect_guard_enabled: bool = True
    reconnect_guard_window_seconds: int = 600
    reconnect_guard_min_session_seconds: int = 60
    reconnect_guard_max_session_seconds: int = 180
    reconnect_guard_threshold: int = 2
    reconnect_guard_quiet_seconds: int = 900
    reconnect_guard_rapid_window_seconds: int = 60
    reconnect_guard_rapid_max_session_seconds: int = 30
    reconnect_guard_rapid_threshold: int = 3
    server_health_enabled: bool = True
    # Players without a Matrix binding: chat forwarded to Matrix / other
    # servers, and Matrix / relay messages shown to them in game.
    unbound_send_chat: bool = False
    unbound_receive_messages: bool = False
    # Join / quit, death and advancement announcements of unbound players.
    unbound_send_join_quit: bool = False
    unbound_send_death: bool = False
    unbound_send_advancement: bool = False
    server_health_grace_seconds: int = 60
    server_health_min_notice_interval_seconds: int = 60
    # "HH:MM-HH:MM" windows during which connection-loss alerts are held back.
    server_health_quiet_windows: tuple[str, ...] = ()
    # "local" (this machine) or an IANA name such as "Asia/Shanghai".
    timezone: str = "local"
    notify_server_start: bool = True
    notify_server_stop: bool = True
    # Optional per-event Matrix rooms; missing kinds fall back to room_id.
    rooms: dict[str, str] = field(default_factory=dict)
    formatting_enabled: bool = True
    update_check_enabled: bool = True
    update_repository: str = "JiangQiYan713/serverchatbot-seallomver"
    update_include_prereleases: bool = True
    update_check_interval_hours: int = 6
    # Automatic route (direct / local proxy) selection for the Matrix connection.
    route_selection_enabled: bool = False
    route_interval_seconds: int = 120
    route_probe_timeout_seconds: int = 5
    route_switch_margin_ms: int = 50
    route_include_direct: bool = True
    route_scan_host: str = "127.0.0.1"
    route_ports: tuple[int, ...] = ()
    route_extra_proxies: tuple[str, ...] = ()
    route_log_each_scan: bool = True
    # Extra targets measured on every route (name → URL); see network.py.
    route_probe_targets: dict[str, str] = field(default_factory=dict)
    # Module updates from the module-<name>-v<version> GitHub releases.
    module_update_check_enabled: bool = True
    module_update_interval_seconds: int = 86_400
    # 2.10.0: Matrix-side "please bind" notice on/off, and Matrix accounts (other bots) the bridge
    # never reminds and never forwards to the game; their # commands still work.
    unbound_reminder_enabled: bool = True
    matrix_ignored_users: tuple[str, ...] = ()

    def room_for(self, kind: str) -> str:
        return self.rooms.get(kind) or self.room_id

    @classmethod
    def load(cls, config_path: Path | None = None) -> "Settings":
        """Reads config.yml; falls back to legacy environment variables
        (Docker deployments from 0.4.x) when no config file exists."""
        path = config_path or default_config_path()
        if path.is_file():
            return cls.from_yaml(path)
        if os.getenv("MATRIX_URL"):
            return cls.from_environment()
        raise FileNotFoundError(
            f"找不到配置文件 {path}；请复制 config.example.yml 为 config.yml 并填写。"
        )

    @classmethod
    def from_yaml(cls, path: Path) -> "Settings":
        return cls.from_mapping(load_yaml(path), path.resolve().parent)

    @classmethod
    def from_mapping(cls, raw: dict[str, Any], base: Path) -> "Settings":
        """Builds settings from parsed YAML; relative paths use ``base``."""
        cfg = _Section(raw, "")
        matrix = cfg.section("matrix")
        websocket = cfg.section("websocket")
        storage = cfg.section("storage")
        binding = cfg.section("binding")
        avatar = cfg.section("avatar")
        guard = cfg.section("reconnect_guard")
        health = cfg.section("health")
        unbound = cfg.section("unbound_players")
        notify = cfg.section("notifications")
        update = cfg.section("update_check")
        module_updates = cfg.section("module_updates")
        formatting = cfg.section("formatting")
        route = cfg.section("network").section("route_selection")
        from ..network import (
            DEFAULT_PORTS,
            parse_ports,
            validate_probe_targets,
            validate_proxy_urls,
        )

        def as_list(value: Any, name: str) -> list[Any]:
            if value is None:
                return []
            if not isinstance(value, list):
                raise ValueError(f"network.route_selection.{name} 必须是列表")
            return value

        route_ports = parse_ports(
            as_list(route.get("ports", list(DEFAULT_PORTS)), "ports"),
            [str(item) for item in as_list(route.get("port_ranges", []), "port_ranges")],
        )
        route_proxies = validate_proxy_urls(as_list(route.get("extra_proxies", []), "extra_proxies"))
        probe_targets = validate_probe_targets(route.data.get("probe_targets"))

        password = str(matrix.get("password", "") or "")
        password_file = str(matrix.get("password_file", "") or "")
        if not password and password_file:
            password = _resolve(base, password_file).read_text(encoding="utf-8").rstrip("\r\n")
        if not password:
            password = _secret("MATRIX_PASSWORD")

        rooms_raw = matrix.section("rooms")
        rooms: dict[str, str] = {}
        for kind in ROOM_KINDS:
            value = str(rooms_raw.get(kind, "") or "").strip()
            if value:
                if not ROOM_ID_PATTERN.fullmatch(value):
                    raise ValueError(f"matrix.rooms.{kind} 必须是 ! 开头的房间 ID 或 # 开头的房间别名")
                rooms[kind] = value

        ignored_raw = matrix.get("ignored_users", []) or []
        if isinstance(ignored_raw, str):
            ignored_raw = [ignored_raw]
        if not isinstance(ignored_raw, list):
            raise ValueError("matrix.ignored_users 必须是列表")
        ignored: list[str] = []
        for item in ignored_raw:
            value = str(item or "").strip()
            if not value:
                continue
            if not MATRIX_USER_PATTERN.fullmatch(value):
                raise ValueError(f"matrix.ignored_users 里的 {value} 不是 Matrix 账号（应为 @名字:服务器）")
            if value not in ignored:
                ignored.append(value)

        windows = health.get("quiet_windows", []) or []
        if isinstance(windows, str):
            windows = [windows]
        if not isinstance(windows, list):
            raise ValueError("health.quiet_windows 必须是列表")

        settings = cls(
            matrix_url=str(matrix.get("homeserver", "")).rstrip("/"),
            matrix_id=str(matrix.get("user_id", "")),
            matrix_password=password,
            room_id=str(matrix.get("room_id", "")),
            ws_host=str(websocket.get("host", "127.0.0.1")),
            ws_port=websocket.positive("port", 8766),
            database_path=_resolve(base, str(storage.get("database", "data/bridge.db"))),
            max_matrix_message_length=matrix.positive("max_message_length", 256),
            bind_token_ttl_seconds=binding.positive("token_ttl_seconds", 600),
            unbound_reminder_cooldown_seconds=binding.positive(
                "unbound_reminder_cooldown_seconds", 300
            ),
            matrix_relay_group=str(matrix.get("relay_group", "main")).strip(),
            binding_mode=str(binding.get("mode", "scoped")).strip().casefold(),
            admin_power_level=matrix.positive("admin_power_level", 50),
            avatar_enabled=avatar.boolean("enabled", True),
            avatar_display_mode=str(avatar.get("display_mode", "text")).strip().casefold(),
            avatar_directory=_resolve(base, str(avatar.get("directory", "data/avatars"))),
            avatar_lookup_timeout_seconds=avatar.positive("lookup_timeout_seconds", 8),
            reconnect_guard_enabled=guard.boolean("enabled", True),
            reconnect_guard_window_seconds=guard.positive("window_seconds", 600),
            reconnect_guard_min_session_seconds=guard.positive("min_session_seconds", 60),
            reconnect_guard_max_session_seconds=guard.positive("max_session_seconds", 180),
            reconnect_guard_threshold=guard.positive("threshold", 2),
            reconnect_guard_quiet_seconds=guard.positive("quiet_seconds", 900),
            reconnect_guard_rapid_window_seconds=guard.positive("rapid_window_seconds", 60),
            reconnect_guard_rapid_max_session_seconds=guard.positive(
                "rapid_max_session_seconds", 30
            ),
            reconnect_guard_rapid_threshold=guard.positive("rapid_threshold", 3),
            server_health_enabled=health.boolean("enabled", True),
            unbound_send_chat=unbound.boolean("send_chat", False),
            unbound_receive_messages=unbound.boolean("receive_messages", False),
            unbound_send_join_quit=unbound.boolean("send_join_quit", False),
            unbound_send_death=unbound.boolean("send_death", False),
            unbound_send_advancement=unbound.boolean("send_advancement", False),
            server_health_grace_seconds=health.positive("grace_seconds", 60),
            server_health_min_notice_interval_seconds=health.positive(
                "min_notice_interval_seconds", 60
            ),
            server_health_quiet_windows=tuple(str(item) for item in windows),
            timezone=str(health.get("timezone", "local") or "local").strip(),
            notify_server_start=notify.boolean("server_start", True),
            notify_server_stop=notify.boolean("server_stop", True),
            rooms=rooms,
            formatting_enabled=formatting.boolean("enabled", True),
            update_check_enabled=update.boolean("enabled", True),
            update_repository=str(
                update.get("repository", "JiangQiYan713/serverchatbot-seallomver")
            ).strip(),
            update_include_prereleases=update.boolean("include_prereleases", True),
            update_check_interval_hours=update.positive("interval_hours", 6),
            route_selection_enabled=route.boolean("enabled", True),
            route_interval_seconds=route.positive("interval_seconds", 120),
            route_probe_timeout_seconds=route.positive("probe_timeout_seconds", 5),
            route_switch_margin_ms=route.positive("switch_margin_ms", 50),
            route_include_direct=route.boolean("include_direct", True),
            route_scan_host=str(route.get("scan_host", "127.0.0.1")).strip(),
            route_ports=route_ports,
            route_extra_proxies=route_proxies,
            route_log_each_scan=route.boolean("log_each_scan", True),
            route_probe_targets=probe_targets,
            module_update_check_enabled=module_updates.boolean("auto_check", True),
            module_update_interval_seconds=parse_duration(
                module_updates.get("interval", "1d"), "module_updates.interval"
            ),
            unbound_reminder_enabled=binding.boolean("unbound_reminder", True),
            matrix_ignored_users=tuple(ignored),
        )
        settings.validate()
        return settings

    @classmethod
    def from_environment(cls) -> "Settings":
        settings = cls(
            matrix_url=os.getenv("MATRIX_URL", "").rstrip("/"),
            matrix_id=os.getenv("MATRIX_ID", ""),
            matrix_password=_secret("MATRIX_PASSWORD"),
            room_id=os.getenv("ROOM_ID", ""),
            ws_host=os.getenv("WS_HOST", "0.0.0.0"),
            ws_port=_positive_int("WS_PORT", 8766),
            database_path=Path(os.getenv("DATABASE_PATH", "/data/bridge.db")),
            max_matrix_message_length=_positive_int("MAX_MATRIX_MESSAGE_LENGTH", 256),
            bind_token_ttl_seconds=_positive_int("BIND_TOKEN_TTL_SECONDS", 600),
            unbound_reminder_cooldown_seconds=_positive_int(
                "UNBOUND_REMINDER_COOLDOWN_SECONDS", 300
            ),
            matrix_relay_group=os.getenv("MATRIX_RELAY_GROUP", "main").strip(),
            binding_mode=os.getenv("BINDING_MODE", "scoped").strip().casefold(),
            admin_power_level=_positive_int("ADMIN_POWER_LEVEL", 50),
            avatar_enabled=_boolean("AVATAR_ENABLED", True),
            avatar_display_mode=os.getenv(
                "AVATAR_DISPLAY_MODE", "text"
            ).strip().casefold(),
            avatar_directory=Path(
                os.getenv("AVATAR_DIRECTORY", "/data/avatars")
            ),
            avatar_lookup_timeout_seconds=_positive_int(
                "AVATAR_LOOKUP_TIMEOUT_SECONDS", 8
            ),
            reconnect_guard_enabled=_boolean("RECONNECT_GUARD_ENABLED", True),
            reconnect_guard_window_seconds=_positive_int(
                "RECONNECT_GUARD_WINDOW_SECONDS", 600
            ),
            reconnect_guard_min_session_seconds=_positive_int(
                "RECONNECT_GUARD_MIN_SESSION_SECONDS", 60
            ),
            reconnect_guard_max_session_seconds=_positive_int(
                "RECONNECT_GUARD_MAX_SESSION_SECONDS", 180
            ),
            reconnect_guard_threshold=_positive_int(
                "RECONNECT_GUARD_THRESHOLD", 2
            ),
            reconnect_guard_quiet_seconds=_positive_int(
                "RECONNECT_GUARD_QUIET_SECONDS", 900
            ),
            reconnect_guard_rapid_window_seconds=_positive_int(
                "RECONNECT_GUARD_RAPID_WINDOW_SECONDS", 60
            ),
            reconnect_guard_rapid_max_session_seconds=_positive_int(
                "RECONNECT_GUARD_RAPID_MAX_SESSION_SECONDS", 30
            ),
            reconnect_guard_rapid_threshold=_positive_int(
                "RECONNECT_GUARD_RAPID_THRESHOLD", 3
            ),
            server_health_enabled=_boolean("SERVER_HEALTH_ENABLED", True),
            server_health_grace_seconds=_positive_int(
                "SERVER_HEALTH_GRACE_SECONDS", 60
            ),
            server_health_min_notice_interval_seconds=_positive_int(
                "SERVER_HEALTH_MIN_NOTICE_INTERVAL_SECONDS", 60
            ),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        settings = self
        if not settings.matrix_relay_group:
            raise ValueError("MATRIX_RELAY_GROUP must not be blank")
        if not settings.matrix_url.startswith("https://"):
            raise ValueError("MATRIX_URL must be an https:// URL")
        if not settings.matrix_id.startswith("@"):
            raise ValueError("MATRIX_ID must be configured")
        if not ROOM_ID_PATTERN.fullmatch(settings.room_id):
            raise ValueError("matrix.room_id 必须是 ! 开头的房间 ID 或 # 开头的房间别名")
        if settings.binding_mode not in {"scoped", "online_uuid"}:
            raise ValueError("BINDING_MODE must be scoped or online_uuid")
        if settings.admin_power_level > 100:
            raise ValueError("ADMIN_POWER_LEVEL must be at most 100")
        if settings.avatar_display_mode not in {"text", "emote"}:
            raise ValueError("AVATAR_DISPLAY_MODE must be text or emote")
        if (
            settings.reconnect_guard_min_session_seconds
            > settings.reconnect_guard_max_session_seconds
        ):
            raise ValueError(
                "RECONNECT_GUARD_MIN_SESSION_SECONDS must not exceed "
                "RECONNECT_GUARD_MAX_SESSION_SECONDS"
            )
        if (
            settings.reconnect_guard_window_seconds
            < settings.reconnect_guard_max_session_seconds
        ):
            raise ValueError(
                "RECONNECT_GUARD_WINDOW_SECONDS must be at least "
                "RECONNECT_GUARD_MAX_SESSION_SECONDS"
            )
        if (
            settings.reconnect_guard_rapid_window_seconds
            < settings.reconnect_guard_rapid_max_session_seconds
        ):
            raise ValueError(
                "RECONNECT_GUARD_RAPID_WINDOW_SECONDS must be at least "
                "RECONNECT_GUARD_RAPID_MAX_SESSION_SECONDS"
            )
        # Imported lazily to keep config importable without zoneinfo data.
        from ..util.schedule import QuietWindows, resolve_timezone

        QuietWindows.parse(settings.server_health_quiet_windows)
        resolve_timezone(settings.timezone)


def load_yaml(path: Path) -> dict[str, Any]:
    import yaml

    with path.open("r", encoding="utf-8") as handle:
        try:
            raw = yaml.safe_load(handle) or {}
        except yaml.YAMLError as error:
            raise ValueError(f"{path} 不是有效的 YAML：{error}") from error
    if not isinstance(raw, dict):
        raise ValueError(f"{path} 顶层必须是映射")
    return raw


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """``override`` wins; nested mappings are merged instead of replaced."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def default_config_path() -> Path:
    explicit = os.getenv("MATRIX_BRIDGE_CONFIG")
    if explicit:
        return Path(explicit)
    # backend/app/config.py -> backend/config.yml
    return Path(__file__).resolve().parents[2] / "config.yml"  # backend/config.yml


def _resolve(base: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else base / path


_DURATION = re.compile(r"\s*(\d+)\s*([smhd]?)\s*", re.IGNORECASE)
_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(value: Any, name: str) -> int:
    """``30m`` / ``6h`` / ``1d`` / plain seconds → seconds (at least 60)."""
    if isinstance(value, bool):
        raise ValueError(f"{name} 应形如 30m、6h、1d")
    match = _DURATION.fullmatch(str(value))
    if match is None:
        raise ValueError(f"{name} 应形如 30m、6h、1d")
    seconds = int(match.group(1)) * _UNITS[match.group(2).lower()]
    if seconds < 60:
        raise ValueError(f"{name} 不能短于 1 分钟")
    return seconds


class _Section:
    def __init__(self, data: Any, prefix: str):
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise ValueError(f"{prefix or '配置'} 必须是映射")
        self.data = data
        self.prefix = prefix

    def _name(self, key: str) -> str:
        return f"{self.prefix}.{key}" if self.prefix else key

    def get(self, key: str, default: Any = None) -> Any:
        value = self.data.get(key, default)
        return default if value is None else value

    def section(self, key: str) -> "_Section":
        return _Section(self.data.get(key), self._name(key))

    def positive(self, key: str, default: int) -> int:
        value = self.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError(f"{self._name(key)} 必须是正整数")
        return value

    def boolean(self, key: str, default: bool) -> bool:
        value = self.get(key, default)
        if not isinstance(value, bool):
            raise ValueError(f"{self._name(key)} 必须是 true 或 false")
        return value
