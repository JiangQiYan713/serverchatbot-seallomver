"""BungeeCord / Waterfall networks (1.7.0): a proxy running MatrixChatBridge's proxy edition.

The proxy connects like any server (its own server-id and token) and says ``role: proxy`` in
hello, listing its sub-servers (``subServers``: name, address, players); ``proxy_status``
updates that list. A sub-server that also runs the Paper plugin is *linked* when its
server-id (or display name) equals the sub-server's name in the proxy's config.yml.

While the proxy is connected it owns chat / join / quit for the whole network: linked
sub-servers are told ``proxied`` in their bridge_policy, their own chat / join / quit (and
social chat / join) are dropped, and group-wide messages (Matrix, relays, #list) go to the
proxy instead of to each of them. Everything else (website requests, deaths, advancements,
jcoin, OP lists…) still goes to the sub-server itself. When the proxy disconnects the
sub-servers are told again and work on their own as before.
"""
from __future__ import annotations

import json
import time
from dataclasses import replace
from typing import Any

from app.database import Server

from ..core.shared import LOGGER

# Sub-server events the proxy reports itself (so linked sub-servers' copies are dropped).
# 2.10.0: the sub-server plugin sends chat itself behind the proxy (keeps its message-format).
SERVER_CHAT_FEATURE = "proxied_chat"
PROXY_OWNED_EVENTS = frozenset({"player_chat", "player_join", "player_quit", "social_chat", "social_join"})
MAX_SUB_SERVERS = 200
MAX_PLAYERS = 2000


def _clean_sub_servers(raw: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()[:64]
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        players = item.get("players")
        reachable = item.get("reachable")
        ping = item.get("pingMs")
        priority = item.get("priority")
        auth = item.get("authServer")
        result.append({
            # 2.7.0 proxies: position in the listeners' priorities (join order, -1 = not listed)
            # and whether AuthMeBungee lists it in authServers (None: AuthMeBungee not installed)
            "priority": priority if isinstance(priority, int) and not isinstance(priority, bool) else -1,
            "authServer": auth if isinstance(auth, bool) else None,
            # 2.6.2 proxies: can the proxy reach it (server list ping); None = not known
            "reachable": reachable if isinstance(reachable, bool) else None,
            "pingMs": ping if isinstance(ping, int) and not isinstance(ping, bool) and ping >= 0 else None,
            "pingError": str(item.get("pingError", ""))[:200],
            "name": name,
            "displayName": str(item.get("displayName", "") or name).strip()[:64] or name,
            "address": str(item.get("address", ""))[:128],
            "motd": str(item.get("motd", ""))[:200],
            "restricted": bool(item.get("restricted")),
            "players": sorted({str(p)[:32] for p in players if isinstance(p, str)}, key=str.casefold)[:MAX_PLAYERS]
            if isinstance(players, list) else [],
        })
        if len(result) >= MAX_SUB_SERVERS:
            break
    return result


def sub_server_state(reachable: bool | None, linked: bool, plugin_online: bool) -> str:
    """What a sub-server is doing, from the proxy's ping and its own plugin's connection:

    ok                 its plugin is connected (and the proxy reaches it, or does not say)
    unreachable        its plugin is connected but the proxy cannot reach it: the address in the
                       proxy's config.yml or a firewall is wrong
    no_plugin          the proxy reaches it, no registered server matches it
    plugin_offline     the proxy reaches it, it is registered but its plugin is not connected
    down               the proxy cannot reach it and its plugin is not connected: not running
    unknown            the proxy is offline or too old to ping, and no plugin is connected
    """
    if plugin_online:
        return "unreachable" if reachable is False else "ok"
    if reachable is None:
        return "unknown"
    if not reachable:
        return "down"
    return "plugin_offline" if linked else "no_plugin"


class ProxyNetwork:
    """BungeeCord / Waterfall networks: see the module docstring."""

    proxy_servers: dict[str, list[dict[str, Any]]]

    def _is_proxy(self, server_id: str) -> bool:
        return self.server_hello.get(server_id, {}).get("role") == "proxy"

    def _sub_servers(self, proxy_id: str) -> list[dict[str, Any]]:
        """The proxy's sub-servers: live while it is connected, else the last list it sent."""
        if proxy_id in self.proxy_servers:
            return self.proxy_servers[proxy_id]
        raw = self.database.get_setting(f"proxy_servers:{proxy_id}")
        try:
            saved = json.loads(raw) if raw else []
        except ValueError:
            saved = []
        return [{**s, "players": [], "reachable": None, "pingMs": None, "pingError": ""}
                for s in _clean_sub_servers(saved)]

    def _known_proxy_ids(self) -> list[str]:
        ids = {sid for sid in self.servers if self._is_proxy(sid)}
        for server in self.database.all_servers():
            if self.database.get_setting(f"proxy_servers:{server.server_id}"):
                ids.add(server.server_id)
        return sorted(ids)

    def _link_for(self, proxy_id: str, name: str) -> str | None:
        """The registered server that is this sub-server: same server-id, else same display name."""
        folded = name.casefold()
        servers = [s for s in self.database.all_servers() if s.server_id != proxy_id]
        for server in servers:
            if server.server_id.casefold() == folded:
                return server.server_id
        for server in servers:
            if (server.display_name or "").casefold() == folded:
                return server.server_id
        return None

    def _proxied_by(self, server_id: str) -> str | None:
        """The connected proxy whose network this server belongs to, if any."""
        for proxy_id in sorted(self.proxy_servers):
            if proxy_id not in self.servers or proxy_id == server_id:
                continue
            for sub in self.proxy_servers[proxy_id]:
                if self._link_for(proxy_id, sub["name"]) == server_id:
                    return proxy_id
        return None

    def _proxied_ids(self) -> set[str]:
        result: set[str] = set()
        for proxy_id, subs in self.proxy_servers.items():
            if proxy_id not in self.servers:
                continue
            for sub in subs:
                linked = self._link_for(proxy_id, sub["name"])
                if linked:
                    result.add(linked)
        return result

    def _proxy_policy(self, server_id: str) -> dict[str, Any]:
        proxy_id = self._proxied_by(server_id)
        if proxy_id is None:
            return {"proxied": False}
        proxy = self.database.get_server(proxy_id)
        # 2.10.0: a sub-server plugin with "proxied_chat" keeps sending its own chat (its
        # message-format / PlaceholderAPI layout); the proxy still owns join / quit.
        return {"proxied": True, "proxy": proxy.display_name if proxy else proxy_id,
                "serverChat": SERVER_CHAT_FEATURE in self._features(server_id)}

    def _sub_owns_chat(self, proxy_id: str, name: str) -> bool:
        """The proxy's chat line for sub-server ``name`` is left to that sub-server's own plugin."""
        linked = self._link_for(proxy_id, name) if name else None
        if linked is None or linked not in self.servers:
            return False
        server = self.database.get_server(linked)
        return bool(server and server.enabled) and SERVER_CHAT_FEATURE in self._features(linked)

    def _sub_label(self, proxy_id: str, name: str) -> str:
        """The registered server's display name, else the proxy's server-names, else the name."""
        linked = self._link_for(proxy_id, name)
        server = self.database.get_server(linked) if linked else None
        if server is not None:
            return server.display_name
        folded = name.casefold()
        sub = next((s for s in self._sub_servers(proxy_id) if s["name"].casefold() == folded), None)
        return sub["displayName"] if sub else name

    def _as_sub_server(self, server: Server, payload: dict[str, Any]) -> Server:
        """An event the proxy reports for one of its sub-servers is labelled with that sub-server
        (bindings, rooms and relay group stay the proxy's)."""
        sub = str(payload.get("server", "")).strip()
        if not sub or not self._is_proxy(server.server_id):
            return server
        return replace(server, display_name=self._sub_label(server.server_id, sub))

    def _drop_proxied_event(self, server_id: str, message_type: str) -> bool:
        if message_type not in PROXY_OWNED_EVENTS:
            return False
        if message_type == "player_chat" and SERVER_CHAT_FEATURE in self._features(server_id):
            return False
        proxy_id = self._proxied_by(server_id)
        if proxy_id is None:
            return False
        LOGGER.debug("%s 的 %s 由代理 %s 转发，已忽略子服的副本", server_id, message_type, proxy_id)
        return True

    async def _accept_proxy_servers(self, proxy_id: str, raw: Any) -> None:
        before = self._proxied_ids()
        subs = _clean_sub_servers(raw)
        self.proxy_servers[proxy_id] = subs
        live = {"players", "reachable", "pingMs", "pingError"}
        saved = json.dumps([{k: v for k, v in s.items() if k not in live} for s in subs], ensure_ascii=False)
        if self.database.get_setting(f"proxy_servers:{proxy_id}") != saved:
            self.database.set_setting(f"proxy_servers:{proxy_id}", saved)
        self.proxy_updated[proxy_id] = time.time()
        await self._refresh_proxied(before)

    async def _proxy_disconnected(self, proxy_id: str) -> None:
        before = self._proxied_ids() | {
            linked for sub in self.proxy_servers.get(proxy_id, [])
            if (linked := self._link_for(proxy_id, sub["name"]))
        }
        self.proxy_servers.pop(proxy_id, None)
        await self._refresh_proxied(before)

    async def _refresh_proxied(self, before: set[str]) -> None:
        """Sends bridge_policy again to sub-servers that joined or left a connected proxy's network."""
        after = self._proxied_ids()
        for server_id in sorted(before ^ after):
            websocket = self.servers.get(server_id)
            if websocket is None or "bridge_policy" not in self._features(server_id):
                continue
            LOGGER.info("服务器 %s %s代理网络", server_id, "加入" if server_id in after else "离开")
            try:
                await self._send_envelope(websocket, "bridge_policy", self._bridge_policy(server_id), server_id)
            except Exception:
                LOGGER.debug("向 %s 重发 bridge_policy 失败", server_id, exc_info=True)

    def networks(self) -> list[dict[str, Any]]:
        """Every proxy the backend knows, with its sub-servers (see MinecraftAPI.networks)."""
        result = []
        for proxy_id in self._known_proxy_ids():
            proxy = self.database.get_server(proxy_id)
            online = proxy_id in self.servers
            hello = self.server_hello.get(proxy_id, {})
            subs = []
            for sub in self._sub_servers(proxy_id):
                linked = self._link_for(proxy_id, sub["name"])
                linked_server = self.database.get_server(linked) if linked else None
                plugin_online = bool(linked and linked in self.servers)
                reachable = sub["reachable"] if online else None
                subs.append({
                    "state": sub_server_state(reachable, linked is not None, plugin_online),
                    "reachable": reachable,
                    "pingMs": sub["pingMs"] if online else None,
                    "pingError": sub["pingError"] if online else "",
                    "name": sub["name"],
                    "displayName": linked_server.display_name if linked_server else sub["displayName"],
                    "address": sub["address"],
                    "restricted": sub["restricted"],
                    "players": list(sub["players"]) if online else [],
                    "onlineCount": len(sub["players"]) if online else 0,
                    "serverId": linked,
                    "pluginOnline": plugin_online,
                    "priority": sub["priority"],
                    "authServer": sub["authServer"],
                })
            result.append({
                "proxyId": proxy_id,
                "displayName": proxy.display_name if proxy else proxy_id,
                "online": online,
                "software": str(hello.get("serverSoftware", "")) if online else "",
                "pluginVersion": str(hello.get("pluginVersion", "")) if online else "",
                "onlineCount": sum(s["onlineCount"] for s in subs),
                "lastSeen": proxy.last_seen if proxy else None,
                "servers": subs,
                "relayGroup": proxy.relay_group if proxy else "",
            })
        return result
