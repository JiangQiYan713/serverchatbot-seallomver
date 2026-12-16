"""SocialModule: the game side (chat, whispers, joins from the plugins; channel
lines and private messages to them), background loops and setup()."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from . import rich
from .store import PUBLIC_CHANNEL, SocialStore

FEATURE = "social"          # what a plugin that answers social.* announces in hello.features
PLAYER = re.compile(r"[A-Za-z0-9_.\-]{1,32}")
ENABLE_SECONDS = 120


@dataclass(frozen=True, slots=True)
class SocialOptions:
    keep_days: int = 30
    max_chars: int = 2000
    game_prefix: str = "&8[&b网页&8] "
    game_format: str = "&8[web]{player_name}: &r{msg}"
    whisper_prefix: str = "&d[网页私信] "
    packet_max_count: int = 100
    packet_refund_hours: int = 24
    packet_sigma_percent: int = 50
    team_create_cost: int = 5000
    team_upgrade_cost: int = 5000
    team_max_level: int = 30
    team_inactive_days: int = 90
    team_log_days: int = 30
    team_leave_hours: int = 2            # after joining, can't leave for this long
    team_join_hours: int = 24            # after leaving, can't join (or create) any team for this long
    team_return_days: int = 7            # after leaving, can't come back to that team for this long
    team_member_log_days: int = 180      # 成员变更记录
    quota_bytes: int = 15 * 1024 * 1024
    max_markdown: int = 20000

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> SocialOptions:
        def section(key: str) -> dict[str, Any]:
            value = raw.get(key)
            if value is None:
                return {}
            if not isinstance(value, dict):
                raise ValueError(f"{key} 必须是配置段")
            return value

        def number(part: dict[str, Any], key: str, default: int, low: int, high: int, where: str) -> int:
            value = part.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{where}.{key} 必须是整数")
            return max(low, min(high, value))

        history, channel, packets = section("history"), section("channel"), section("red_packets")
        teams, profiles = section("teams"), section("profiles")
        return cls(
            keep_days=number(history, "keep_days", 30, 1, 3650, "history"),
            max_chars=number(channel, "max_chars", 2000, 10, 20000, "channel"),
            game_prefix=str(channel.get("game_prefix", cls.game_prefix))[:60],
            game_format=_game_format(channel.get("game_format", cls.game_format)),
            whisper_prefix=str(channel.get("whisper_prefix", cls.whisper_prefix))[:60],
            packet_max_count=number(packets, "max_count", 100, 1, 1000, "red_packets"),
            packet_refund_hours=number(packets, "refund_hours", 24, 1, 720, "red_packets"),
            packet_sigma_percent=number(packets, "default_sigma_percent", 50, 0, 500, "red_packets"),
            team_create_cost=number(teams, "create_cost", 5000, 0, 2_000_000_000, "teams"),
            team_upgrade_cost=number(teams, "upgrade_cost", 5000, 0, 2_000_000_000, "teams"),
            team_max_level=number(teams, "max_level", 30, 1, 1000, "teams"),
            team_inactive_days=number(teams, "inactive_days", 90, 1, 3650, "teams"),
            team_log_days=number(teams, "log_days", 30, 1, 3650, "teams"),
            team_leave_hours=number(teams, "leave_after_hours", 2, 0, 8760, "teams"),
            team_join_hours=number(teams, "join_again_hours", 24, 0, 8760, "teams"),
            team_return_days=number(teams, "return_days", 7, 0, 3650, "teams"),
            team_member_log_days=number(teams, "member_log_days", 180, 1, 3650, "teams"),
            quota_bytes=number(profiles, "attachment_quota_mb", 15, 0, 1024, "profiles") * 1024 * 1024,
            max_markdown=number(profiles, "max_markdown_chars", 20000, 100, 200000, "profiles"),
        )


def _game_format(raw: Any) -> str:
    text = str(raw or "").strip()[:200]
    if "{msg}" not in text:
        raise ValueError("channel.game_format 里必须有 {msg}（消息内容），例如 &8[web]{player_name}: &r{msg}")
    return text


class SocialModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: SocialOptions):
        super().__init__(context)
        self.options = options
        self.store: SocialStore | None = None
        self._directory: tuple[float, dict[str, dict[str, Any]]] = (0.0, {})
        self.web: Any = None
        self._enabled: dict[str, float] = {}       # server → when social.enable was last sent
        self._listener_on: Any = None              # the minecraft service we listen on
        self._daily = 0.0
        context.provide("social", self)
        context.console_command("social", self._console, "social  社交模块状态")

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        website = self.context.service("website")
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite 2.1.0+（网页）：请先安装并启用它")
        if not hasattr(website, "File"):
            raise ModuleError("module_MCwebsite 版本过旧：社交模块需要 2.1.0+，请先 module update MCwebsite")
        self.store = SocialStore(self.context.data_dir / "social.db")
        from .web import SocialWeb
        self.web = SocialWeb(self)
        self._register()
        self.context.spawn(self._loop())

    async def stop(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None:
            website.unregister(self.web)
        minecraft = self.minecraft()
        if minecraft is not None and hasattr(minecraft, "remove_event_listener"):
            minecraft.remove_event_listener("social_", self.on_game_event)
        if self.store is not None:
            self.store.close()
            self.store = None

    def _register(self) -> None:
        """(Again) after module_MCwebsite / module_MCserver were reloaded."""
        website = self.context.service("website")
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)
        minecraft = self.minecraft()
        if minecraft is not None and minecraft is not self._listener_on and hasattr(minecraft, "add_event_listener"):
            minecraft.add_event_listener("social_", self.on_game_event)
            self._listener_on = minecraft
            self._enabled.clear()

    def website(self) -> Any | None:
        return self.context.service("website")

    def minecraft(self) -> Any | None:
        return self.context.service("minecraft")

    def jcoin(self) -> Any | None:
        jcoin = self.context.service("jcoin")
        return jcoin if jcoin is not None and getattr(jcoin, "store", None) is not None else None

    # ------------------------------------------------------------ for module_jcoin

    def contributed(self, name: str, since: float) -> int:
        """Coins the player gave to their team since ``since`` (task condition team contribute)."""
        return self.store.contributed(name, since) if self.store is not None else 0

    # ------------------------------------------------------------ servers

    def social_servers(self) -> list[dict[str, Any]]:
        minecraft = self.minecraft()
        if minecraft is None:
            return []
        # Sub-servers behind a connected BungeeCord proxy are reached through the proxy (MCserver 1.7.0).
        return [s for s in minecraft.servers() if FEATURE in (s.get("features") or []) and not s.get("proxiedBy")]

    def server_directory(self) -> dict[str, dict[str, Any]]:
        """Every server known to the backend, connected or not (module_MCserver 1.6.0+; older
        versions: only the connected ones): server id → displayName, online. Cached briefly
        (a page of messages asks for each message)."""
        now = time.monotonic()
        if now - self._directory[0] < 2:
            return self._directory[1]
        minecraft = self.minecraft()
        if minecraft is None:
            servers: list[dict[str, Any]] = []
        elif hasattr(minecraft, "known_servers"):
            servers = minecraft.known_servers()
        else:
            servers = [{**s, "online": True} for s in minecraft.servers()]
        directory = {s["serverId"]: s for s in servers}
        # Sub-servers of a BungeeCord proxy without their own plugin: "<proxy>/<name>" (MCserver 1.7.0)
        for network in minecraft.networks() if minecraft is not None and hasattr(minecraft, "networks") else []:
            for sub in network.get("servers") or []:
                if not sub.get("serverId"):
                    directory[f"{network['proxyId']}/{sub['name']}"] = {
                        "serverId": f"{network['proxyId']}/{sub['name']}", "displayName": sub.get("displayName") or sub["name"],
                        "online": bool(network.get("online"))}
        self._directory = (now, directory)
        return directory

    def message_server(self, server_id: str, payload: dict[str, Any]) -> str:
        """The server a game line is shown from: a proxy's line carries its sub-server (``server``),
        which is the registered server with the same name, else "<proxy>/<name>"."""
        sub = str(payload.get("server", "")).strip()
        minecraft = self.minecraft()
        if not sub or minecraft is None or not hasattr(minecraft, "networks"):
            return server_id
        for network in minecraft.networks():
            if network.get("proxyId") != server_id:
                continue
            for member in network.get("servers") or []:
                if member.get("name", "").casefold() == sub.casefold():
                    return member.get("serverId") or f"{server_id}/{member['name']}"
        return server_id

    def server_name(self, server_id: str) -> str:
        known = self.server_directory().get(server_id)
        return str(known.get("displayName") or server_id) if known else server_id

    # ------------------------------------------------------------ relay groups (1.7)

    def channel_groups(self) -> list[dict[str, Any]]:
        """The public channel has one view per relay group (互通组, module_MCserver 1.9.0+):
        ``id``, ``name`` (the owner can rename it), ``matrix`` (the backend's own group, first).
        Without module_MCserver 1.9.0 there is one group, id ""."""
        minecraft = self.minecraft()
        if minecraft is not None and hasattr(minecraft, "groups"):
            groups = [{"id": g["id"], "name": g["name"], "matrix": bool(g.get("matrix"))} for g in minecraft.groups()]
            if groups:
                return groups
        return [{"id": "", "name": "", "matrix": True}]

    def default_group(self) -> str:
        groups = self.channel_groups()
        return next((g["id"] for g in groups if g["matrix"]), groups[0]["id"])

    def group_routes(self, group: str) -> list[str]:
        """Message routes shown in a group's view: lines from before 1.7 ('') are in the default group."""
        return [group, ""] if group == self.default_group() else [group]

    def server_group(self, server_id: str) -> str:
        """The relay group a connected server is registered in (the default group when not known)."""
        minecraft = self.minecraft()
        if minecraft is not None:
            for server in minecraft.servers():
                if server.get("serverId") == server_id and server.get("relayGroup"):
                    return str(server["relayGroup"])
            # not connected now: the backend's registration (module_MCserver 1.9.0)
            known = getattr(minecraft, "known_servers", None)
            for server in known() if callable(known) else []:
                if server.get("serverId") == server_id and server.get("relayGroup"):
                    return str(server["relayGroup"])
        return self.default_group()

    def bridge_settings(self) -> dict[str, dict[str, bool]]:
        """Every known server (connected with the feature, or configured before) → toGame / fromGame."""
        saved = self.store.bridge() if self.store is not None else {}
        result = {}
        for server in self.social_servers():
            result[server["serverId"]] = saved.get(server["serverId"], {"toGame": True, "fromGame": True})
        for sid, values in saved.items():
            result.setdefault(sid, values)
        return result

    async def _enable_servers(self) -> None:
        minecraft = self.minecraft()
        if minecraft is None:
            return
        now = time.time()
        for server in self.social_servers():
            sid = server["serverId"]
            if now - self._enabled.get(sid, 0) < ENABLE_SECONDS:
                continue
            try:
                result = await minecraft.request(sid, "social.enable", {"chat": True, "whisper": True, "join": True},
                                                 timeout=10)
            except minecraft.RequestError as error:
                self.context.logger.debug("social.enable %s：%s", sid, error)
                continue
            self._enabled[sid] = now
            for name in result.get("online") or []:
                if isinstance(name, str) and PLAYER.fullmatch(name) and self.store is not None:
                    self.store.remember_name(name)
                    self.store.touch(name, "game")

    # ------------------------------------------------------------ game → website

    async def on_game_event(self, server_id: str, message_type: str, payload: dict[str, Any]) -> None:
        store = self.store
        name = str(payload.get("player", ""))
        if store is None or not PLAYER.fullmatch(name):
            return
        store.remember_name(name)
        store.touch(name, "game")
        website = self.website()
        if website is not None and payload.get("skinTexture") and hasattr(website, "remember_skin"):
            website.remember_skin(name, str(payload["skinTexture"]))
        if message_type == "social_chat":
            if not self.bridge_settings().get(server_id, {"fromGame": True})["fromGame"]:
                return
            html, plain = rich.plugin_line(payload)
            if not plain.strip():
                return
            store.add_message(PUBLIC_CHANNEL, name, "game", html, plain, server=self.message_server(server_id, payload),
                              extra={"text": str(payload.get("text", ""))[:4000]}, route=self.server_group(server_id))
        elif message_type == "social_whisper":
            target = str(payload.get("to", ""))
            if not PLAYER.fullmatch(target) or not store.friends(name, target):
                return   # only whispers between friends are kept (as their private messages)
            if self.web is not None and not self.web.allowed(target, name, "dm"):
                return
            try:
                html, plain = rich.clean(str(payload.get("text", "")), self.options.max_chars, is_html=False)
            except rich.TextError:
                return
            store.remember_name(target)
            channel = store.dm_channel(name, target)
            store.add_message(channel["id"], name, "text", html, plain, server=server_id)

    # ------------------------------------------------------------ website → game

    async def say_in_game(self, name: str, html: str, group: str | None = None) -> int:
        """A public-channel line on the servers of that relay group (default: the backend's) the
        moderators chose; returns how many servers."""
        minecraft = self.minecraft()
        if minecraft is None:
            return 0
        bridge = self.bridge_settings()
        group = self.default_group() if group is None else group
        default = self.default_group()
        sent = 0
        for server in self.social_servers():
            if not bridge.get(server["serverId"], {"toGame": True})["toGame"]:
                continue
            if (server.get("relayGroup") or default) != group:
                continue
            try:
                await minecraft.request(server["serverId"], "social.say", {
                    "format": self.options.game_format, "prefix": self.options.game_prefix, "name": name, "html": html},
                    timeout=10)
                sent += 1
            except minecraft.RequestError:
                continue
        return sent

    async def tell_in_game(self, sender: str, recipient: str, html: str) -> str:
        """A private message to the recipient on the server they are on; returns that server or ""."""
        minecraft = self.minecraft()
        if minecraft is None:
            return ""
        for server in self.social_servers():
            try:
                result = await minecraft.request(server["serverId"], "social.tell", {
                    "to": recipient, "from": sender, "html": html, "prefix": self.options.whisper_prefix}, timeout=10)
            except minecraft.RequestError:
                continue
            if result.get("delivered"):
                return server["serverId"]
        return ""

    # ------------------------------------------------------------ loops

    async def _loop(self) -> None:
        while True:
            try:
                self._register()
                await self._enable_servers()
                if self.web is not None:
                    await self.web.refund_packets()
                if time.time() - self._daily > 3600:
                    self._daily = time.time()
                    await self._hourly()
            except Exception:
                self.context.logger.exception("社交模块后台任务失败")
            await asyncio.sleep(30)

    async def _hourly(self) -> None:
        store = self.store
        if store is None:
            return
        removed = store.purge_messages(time.time() - self.options.keep_days * 86400)
        if removed:
            self.context.logger.info("已删除 %d 条超过 %d 天的消息", removed, self.options.keep_days)
        store.purge_pool_log(time.time() - self.options.team_log_days * 86400)
        store.purge_team_events(time.time() - max(self.options.team_member_log_days, self.options.team_return_days) * 86400)
        if self.web is not None:
            await self.web.check_inactive_leaders()

    # ------------------------------------------------------------ status

    async def _console(self, args: str) -> None:
        store = self.store
        if store is None:
            self.context.logger.info("社交模块没有运行")
            return
        servers = self.social_servers()
        teams = store.teams()
        self.context.logger.info("社交：%d 台服务器支持游戏互通（%s），%d 个团队，公共频道 %d 位成员",
                                 len(servers), "、".join(s["displayName"] for s in servers) or "无", len(teams),
                                 sum(1 for m in store.members(PUBLIC_CHANNEL) if not m["left_at"]))


def setup(context: ModuleContext) -> SocialModule:
    try:
        options = SocialOptions.from_config(context.config or {})
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_social.yml：{error}") from error
    return SocialModule(context, options)
