"""config_MCwebsite.yml → WebsiteOptions."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..https.certs import HttpsOptions

REQUIRED_PLUGINS = ("AuthMe", "PlaceholderAPI")


def _section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{key} 必须是一个配置段")
    return value


def _int(section: dict[str, Any], key: str, default: int, name: str, low: int = 1) -> int:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < low:
        raise ValueError(f"{name}.{key} 必须是不小于 {low} 的整数")
    return value


def _bool(section: dict[str, Any], key: str, default: bool, name: str) -> bool:
    value = section.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"{name}.{key} 必须是 true 或 false")
    return value


def _placeholders(raw: Any, name: str) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{name} 必须是 名称: 变量 的列表")
    return {str(k)[:32]: str(v)[:200] for k, v in list(raw.items())[:16]}


@dataclass(frozen=True, slots=True)
class WebsiteOptions:
    title: str
    host: str
    port: int
    public_origin: str
    trusted_proxies: tuple[Any, ...]
    server_id: str
    allow_guest: bool
    require_binding: bool
    session_hours: int
    failure_window_seconds: int
    max_failures_ip: int
    max_failures_account: int
    captcha_after: int
    owners: frozenset[str]
    placeholders: dict[str, str]
    integration_placeholders: dict[str, dict[str, str]]
    dynmap_url: str
    allow_css: bool
    max_css_bytes: int
    https: HttpsOptions
    max_skin_copies: int = 10
    vanilla_textures: bool = True
    resource_pack_url: str = ""      # "" = what the server reports, "none" = no pack
    resource_pack_max_bytes: int = 100 * 1024 * 1024
    # Servers whose plugin supplies player data; () = every connected server.
    data_servers: tuple[str, ...] = ()
    skin_server_id: str = ""
    skin_name_placeholder: str = "%skinsrestorer_skin_name%"
    password_change: bool = True
    allow_register: bool = True
    password_min_length: int = 6
    export_enabled: bool = True
    export_cooldown_seconds: int = 600
    export_keep_seconds: int = 6 * 3600
    export_parallel: int = 1
    export_step_delay: float = 0.3
    share_enabled: bool = True
    share_max_bytes: int = 1024 * 1024 * 1024
    share_guest_download: bool = False
    dynmap_embed: bool = True
    css_library: bool = True
    css_pending_per_player: int = 5
    css_library_review: bool = True
    server_skin_library: bool = True
    library_per_player: int = 20
    server_packs: bool = True
    extra_pack_urls: tuple[str, ...] = ()
    plugins_check_latest: bool = True
    plugins_cache_seconds: int = 12 * 3600
    feedback_repository: str = "JiangQiYan713/serverchatbot-seallomver"
    feedback_check_seconds: int = 30 * 60
    leaderboards_enabled: bool = True
    leaderboards_guests: bool = True
    leaderboards_top: int = 10
    leaderboards_hidden: tuple[str, ...] = ()
    leaderboards_names: tuple[tuple[str, str], ...] = ()
    leaderboards_cache_seconds: int = 30
    # 2.10.0: 多服运算排行榜 are worked out again when older than this
    combo_refresh_seconds: int = 300
    # 2.10.0: 服务器性能历史
    perf_enabled: bool = True
    perf_interval_seconds: int = 60
    perf_keep_days: int = 30
    birthdays_enabled: bool = True
    birthdays_upcoming_days: int = 30
    birthdays_past_days: int = 5
    birthdays_greet: bool = True
    birthdays_announce: bool = True
    birthdays_gift_role: str = "op"
    birthdays_title: str = "&6生日快乐！"
    birthdays_subtitle: str = "&e{player}，祝你生日快乐"
    birthdays_message: str = "&d✿ {player}，今天是你的生日，祝你生日快乐！"
    birthdays_announce_message: str = "&e✦ 今天是 &6{player} &e的生日，大家一起祝 TA 生日快乐吧！"
    #: website-wide area → "owner" (elevated owners only) or "op" (also OPs of any server)
    management: dict[str, str] = field(default_factory=dict)
    #: 2.11.0-beta.12: login.external_captcha — Cloudflare Turnstile / Google reCAPTCHA after an IP failed this
    #: many of the site's own captchas ("" provider = never)
    external_captcha: str = ""
    external_captcha_site_key: str = ""
    external_captcha_secret: str = ""
    external_captcha_after: int = 10

    @classmethod
    def from_config(cls, raw: dict[str, Any], data_dir: Path, config_base: Path) -> "WebsiteOptions":
        site = _section(raw, "site")
        server = _section(raw, "server")
        minecraft = _section(raw, "minecraft")
        login = _section(raw, "login")
        info = _section(raw, "player_info")
        dynmap = _section(raw, "dynmap")
        custom = _section(raw, "customization")
        skins = _section(raw, "skins")
        password = _section(raw, "password")
        export = _section(raw, "export")
        share = _section(raw, "share")
        plugins = _section(raw, "plugins")
        feedback = _section(raw, "feedback")
        boards = _section(raw, "leaderboards")
        birthdays = _section(raw, "birthdays")
        performance = _section(raw, "performance")
        hidden = boards.get("hidden") or []
        if not isinstance(hidden, list):
            raise ValueError("leaderboards.hidden 必须是排行榜名称列表")
        board_names = boards.get("names") or {}
        if not isinstance(board_names, dict):
            raise ValueError("leaderboards.names 必须是 排行榜: 显示名称 的列表")
        repository = str(feedback.get("repository", "JiangQiYan713/serverchatbot-seallomver") or "").strip()
        if repository and not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", repository):
            raise ValueError("feedback.repository 必须是 GitHub 的 用户名/仓库名")
        data_servers = minecraft.get("data_servers") or []
        if not isinstance(data_servers, list):
            raise ValueError("minecraft.data_servers 必须是服务器 ID 列表")
        inventory = _section(raw, "inventory")
        pack_url = str(inventory.get("resource_pack_url", "") or "").strip()
        if pack_url and pack_url.casefold() != "none" and urlsplit(pack_url).scheme not in {"http", "https"}:
            raise ValueError("inventory.resource_pack_url 必须是 http(s) 网址、none 或留空")
        extra_packs = inventory.get("extra_resource_packs") or []
        if not isinstance(extra_packs, list) or len(extra_packs) > 10 or any(
                not isinstance(u, str) or urlsplit(u.strip()).scheme not in {"http", "https"} for u in extra_packs):
            raise ValueError("inventory.extra_resource_packs 必须是最多 10 个 http(s) 网址的列表")

        public_url = str(server.get("public_url", "") or "").strip().rstrip("/")
        origin = ""
        if public_url:
            parts = urlsplit(public_url)
            if parts.scheme != "https" or not parts.netloc:
                raise ValueError("server.public_url 必须是 https://域名[:端口]")
            origin = f"https://{parts.netloc}"
        proxies = []
        for item in server.get("trusted_proxies") or []:
            try:
                proxies.append(ipaddress.ip_network(str(item), strict=False))
            except ValueError as error:
                raise ValueError(f"server.trusted_proxies 中的 {item!r} 不是 IP 或网段") from error
        management_raw = _section(raw, "management")
        management = {}
        for area, who in management_raw.items():
            value = str(who).strip().lower()
            if value not in {"owner", "op"}:
                raise ValueError(f"management.{area} 只能是 owner 或 op")
            management[str(area)] = value
        owners = raw.get("owners") or []
        if not isinstance(owners, list):
            raise ValueError("owners 必须是游戏名列表")
        dynmap_url = str(dynmap.get("url", "") or "").strip()
        if dynmap_url and urlsplit(dynmap_url).scheme not in {"http", "https"}:
            raise ValueError("dynmap.url 必须以 http:// 或 https:// 开头")
        integrations = info.get("integrations") or {}
        if not isinstance(integrations, dict):
            raise ValueError("player_info.integrations 必须是 插件名: {名称: 变量} 的配置段")
        return cls(
            title=str(site.get("title", "我的世界服务器") or "我的世界服务器")[:60],
            host=str(server.get("host", "0.0.0.0")),
            port=_int(server, "port", 8443, "server"),
            public_origin=origin,
            trusted_proxies=tuple(proxies),
            server_id=str(minecraft.get("server_id", "") or "").strip(),
            allow_guest=_bool(login, "allow_guest", True, "login"),
            allow_register=_bool(login, "allow_register", True, "login"),
            require_binding=_bool(login, "require_matrix_binding", False, "login"),
            session_hours=_int(login, "session_hours", 72, "login"),
            failure_window_seconds=_int(login, "failure_window_minutes", 15, "login") * 60,
            # 2.11.0-beta.11: failures for the account or from the IP only ask for a captcha
            # (captcha_after_failures); these hard limits are per IP, and per account + IP
            max_failures_ip=_int(login, "max_failures_per_ip", 30, "login"),
            max_failures_account=_int(login, "max_failures_per_account", 10, "login"),
            captcha_after=_int(login, "captcha_after_failures", 5, "login"),
            owners=frozenset(str(o).strip().casefold() for o in owners if str(o).strip()),
            placeholders=_placeholders(info.get("placeholders"), "player_info.placeholders"),
            integration_placeholders={
                str(plugin): _placeholders(values, f"player_info.integrations.{plugin}")
                for plugin, values in integrations.items()
            },
            dynmap_url=dynmap_url,
            allow_css=_bool(custom, "allow_custom_css", True, "customization"),
            max_css_bytes=_int(custom, "max_css_kb", 64, "customization") * 1024,
            https=HttpsOptions.from_config(raw.get("https"), data_dir, config_base),
            max_skin_copies=min(_int(skins, "max_copies", 10, "skins"), 50),
            vanilla_textures=_bool(inventory, "vanilla_textures", True, "inventory"),
            resource_pack_url=pack_url,
            resource_pack_max_bytes=_int(inventory, "resource_pack_max_mb", 100, "inventory") * 1024 * 1024,
            data_servers=tuple(str(item).strip() for item in data_servers if str(item).strip()),
            skin_server_id=str(skins.get("server_id", "") or "").strip(),
            skin_name_placeholder=str(skins.get("name_placeholder", "%skinsrestorer_skin_name%") or "").strip()[:200],
            password_change=_bool(password, "allow_change", True, "password"),
            password_min_length=_int(password, "min_length", 6, "password"),
            export_enabled=_bool(export, "enabled", True, "export"),
            export_cooldown_seconds=_int(export, "cooldown_minutes", 10, "export", low=0) * 60,
            export_keep_seconds=_int(export, "keep_hours", 6, "export") * 3600,
            export_parallel=min(_int(export, "max_parallel", 1, "export"), 4),
            export_step_delay=_int(export, "step_delay_ms", 300, "export", low=0) / 1000,
            share_enabled=_bool(share, "enabled", True, "share"),
            share_max_bytes=_int(share, "max_upload_mb", 1024, "share") * 1024 * 1024,
            share_guest_download=_bool(share, "allow_guest_download", False, "share"),
            dynmap_embed=_bool(dynmap, "embed", True, "dynmap"),
            css_library=_bool(custom, "public_library", True, "customization"),
            css_pending_per_player=_int(custom, "max_pending_per_player", 5, "customization", low=1),
            css_library_review=_bool(custom, "review", True, "customization"),
            server_skin_library=_bool(skins, "server_library", True, "skins"),
            library_per_player=_int(skins, "library_per_player", 20, "skins"),
            server_packs=_bool(inventory, "server_packs", True, "inventory"),
            extra_pack_urls=tuple(u.strip() for u in extra_packs),
            plugins_check_latest=_bool(plugins, "check_latest", True, "plugins"),
            plugins_cache_seconds=_int(plugins, "cache_hours", 12, "plugins") * 3600,
            feedback_repository=repository,
            feedback_check_seconds=_int(feedback, "check_minutes", 30, "feedback", low=0) * 60,
            leaderboards_enabled=_bool(boards, "enabled", True, "leaderboards"),
            leaderboards_guests=_bool(boards, "guests", True, "leaderboards"),
            leaderboards_top=min(_int(boards, "top", 10, "leaderboards"), 20),
            leaderboards_hidden=tuple(str(b).strip() for b in hidden[:200] if str(b).strip()),
            leaderboards_names=tuple((str(k)[:100], str(v)[:40]) for k, v in list(board_names.items())[:200]),
            leaderboards_cache_seconds=_int(boards, "cache_seconds", 30, "leaderboards", low=0),
            combo_refresh_seconds=_int(boards, "combo_refresh_seconds", 300, "leaderboards", low=30),
            perf_enabled=_bool(performance, "enabled", True, "performance"),
            perf_interval_seconds=_int(performance, "interval_seconds", 60, "performance", low=15),
            perf_keep_days=min(_int(performance, "keep_days", 30, "performance"), 365),
            birthdays_enabled=_bool(birthdays, "enabled", True, "birthdays"),
            birthdays_upcoming_days=min(_int(birthdays, "upcoming_days", 30, "birthdays", low=0), 366),
            birthdays_past_days=min(_int(birthdays, "past_days", 5, "birthdays", low=0), 60),
            birthdays_greet=_bool(birthdays, "greet_in_game", True, "birthdays"),
            birthdays_announce=_bool(birthdays, "announce", True, "birthdays"),
            birthdays_gift_role="owner" if str(birthdays.get("gift_role", "op")).strip().lower() == "owner" else "op",
            birthdays_title=str(birthdays.get("title", cls.birthdays_title))[:100],
            birthdays_subtitle=str(birthdays.get("subtitle", cls.birthdays_subtitle))[:100],
            birthdays_message=str(birthdays.get("message", cls.birthdays_message))[:300],
            birthdays_announce_message=str(birthdays.get("announce_message", cls.birthdays_announce_message))[:300],
            management=management,
            **_external_captcha(login),
        )


EXTERNAL_CAPTCHAS = ("turnstile", "recaptcha")


def _external_captcha(login: dict[str, Any]) -> dict[str, Any]:
    """login.external_captcha: {provider: turnstile | recaptcha | none, site_key, secret_key, after_failures}."""
    raw = login.get("external_captcha") or {}
    if not isinstance(raw, dict):
        raise ValueError("login.external_captcha 必须是一个小节（provider / site_key / secret_key / after_failures）")
    provider = str(raw.get("provider", "none") or "none").strip().lower()
    if provider in ("none", "off", ""):
        return {}
    if provider not in EXTERNAL_CAPTCHAS:
        raise ValueError("login.external_captcha.provider 只能是 turnstile、recaptcha 或 none")
    site_key, secret = str(raw.get("site_key", "") or "").strip(), str(raw.get("secret_key", "") or "").strip()
    if not site_key or not secret:
        raise ValueError("login.external_captcha 需要 site_key 和 secret_key")
    after = raw.get("after_failures", 10)
    if not isinstance(after, int) or isinstance(after, bool) or after < 1:
        raise ValueError("login.external_captcha.after_failures 必须是正整数")
    return {"external_captcha": provider, "external_captcha_site_key": site_key, "external_captcha_secret": secret,
            "external_captcha_after": after}
