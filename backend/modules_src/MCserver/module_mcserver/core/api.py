"""The "minecraft" service other modules use (game, MCwebsite): servers, bindings, plugin requests."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .shared import InGameCommand

if TYPE_CHECKING:
    from .module import MinecraftModule


class PluginRequestError(Exception):
    pass


class MinecraftAPI:
    """Shared with other modules as service "minecraft" (see module_game)."""

    #: Raised by request(); catch it as ``minecraft.RequestError``.
    RequestError = PluginRequestError

    def __init__(self, module: "MinecraftModule"):
        self._module = module

    def register_ingame_command(self, name: str, handler: InGameCommand) -> None:
        """Players typing ``#name …`` in game call ``handler`` instead of chatting."""
        self._module.ingame_commands[name.casefold()] = handler

    def unregister_ingame_command(self, name: str) -> None:
        self._module.ingame_commands.pop(name.casefold(), None)

    def add_event_listener(self, prefix: str, callback: Any) -> None:
        """1.5.0+: messages from the plugins whose type starts with ``prefix``
        (e.g. ``social_`` from module_social's plugin feature) go to
        ``await callback(server_id, message_type, payload)`` instead of being
        ignored as unknown. They are best-effort (not acknowledged)."""
        self._module.event_listeners[prefix] = callback

    def remove_event_listener(self, prefix: str, callback: Any = None) -> None:
        if callback is None or self._module.event_listeners.get(prefix) is callback:
            self._module.event_listeners.pop(prefix, None)

    def player_name_for(self, matrix_id: str) -> str | None:
        """The first Minecraft name bound to a Matrix account, if any."""
        binding = self._module.database.get_binding_by_matrix(matrix_id)
        return binding.player_id if binding is not None else None

    async def broadcast(self, group: str, sender_name: str, body: str) -> None:
        """Shows ``body`` in game on every connected server of ``group``."""
        await self._module.broadcast_bot_message(group, sender_name, body)

    async def tell_server(self, server_id: str, sender_name: str, body: str) -> None:
        await self._module.tell_server(server_id, sender_name, body)

    def servers(self) -> list[dict[str, Any]]:
        """Connected servers with what their plugin announced in hello:
        ``serverId``, ``displayName``, ``pluginVersion``, ``platform``,
        ``features`` (list), ``integrations`` (plugin name → version or
        None when not installed), ``address`` (the IP the plugin connects
        from; 1.4.0+), ``role`` ("proxy" for a BungeeCord proxy, else "server") and
        ``proxiedBy`` (the connected proxy this sub-server is behind, or None; 1.7.0+)."""
        return self._module.connected_server_info()

    def known_servers(self) -> list[dict[str, Any]]:
        """1.6.0+: every registered server, connected or not (the backend's own server table,
        so a server that is offline keeps its name): ``serverId`` (the stable, unique id the
        server's plugin connects with, checked against its own token), ``displayName``,
        ``online`` (connected now), ``enabled`` and ``lastSeen`` (ISO time or None). Servers
        that are connected but no longer registered are listed too."""
        online = {s["serverId"]: s for s in self._module.connected_server_info()}
        result = []
        for server in self._module.database.all_servers():
            result.append({"serverId": server.server_id, "displayName": server.display_name or server.server_id,
                           "online": server.server_id in online, "enabled": bool(server.enabled),
                           "lastSeen": server.last_seen, "relayGroup": getattr(server, "relay_group", "")})
        listed = {s["serverId"] for s in result}
        for server_id, info in online.items():
            if server_id not in listed:
                result.append({"serverId": server_id, "displayName": info.get("displayName") or server_id,
                               "online": True, "enabled": True, "lastSeen": None,
                               "relayGroup": info.get("relayGroup", "")})
        # 1.7.0: role "proxy" / "server" and the connected proxy a sub-server belongs to
        module = self._module
        proxies = {n["proxyId"] for n in module.networks()} if hasattr(module, "networks") else set()
        for entry in result:
            entry["role"] = "proxy" if entry["serverId"] in proxies else "server"
            entry["proxiedBy"] = module._proxied_by(entry["serverId"]) if hasattr(module, "_proxied_by") else None
        return result

    def groups(self) -> list[dict[str, Any]]:
        """1.9.0+: the relay groups (互通组): ``id`` (the relay_group servers are registered with,
        never changes), ``name`` (set by the owner, else the id), ``matrix`` (the backend's own group,
        the one the Matrix room is in) and ``servers`` (registered server ids in it). The backend's
        group is always listed, first."""
        return self._module.relay_groups()

    def rename_group(self, group_id: str, name: str) -> None:
        """1.9.0+: the display name of a relay group; "" goes back to the id. ValueError when
        no registered server uses the group (and it is not the backend's)."""
        self._module.rename_relay_group(group_id, name)

    def group_name(self, group_id: str) -> str:
        """1.9.0+: the display name of a relay group (its id when not named)."""
        return self._module.relay_group_name(group_id)

    def networks(self) -> list[dict[str, Any]]:
        """1.7.0+: BungeeCord / Waterfall proxies running the proxy edition, connected or not:
        ``proxyId``, ``displayName``, ``online``, ``software``, ``pluginVersion``, ``onlineCount``,
        ``lastSeen`` and ``servers`` (every sub-server in the proxy's config: ``name``,
        ``displayName``, ``address``, ``restricted``, ``players``, ``onlineCount``, ``serverId``
        = the registered server with the Paper plugin that is this sub-server, or None, and
        ``pluginOnline``; 1.8.3+: ``reachable`` (the proxy's ping, None when unknown), ``pingMs``,
        ``pingError`` and ``state``: ok / unreachable / no_plugin / plugin_offline / down / unknown,
        see bridge.proxy.sub_server_state; 1.9.0+: ``priority`` (position in the proxy's listener
        priorities, the order players are sent to, -1 = not listed) and ``authServer`` (listed in
        AuthMeBungee's authServers; None when AuthMeBungee is not on the proxy); the network has
        ``relayGroup``). Players are only known while the proxy is connected."""
        return self._module.networks()

    def player_bindings(self, player_name: str) -> list[dict[str, Any]]:
        """1.9.1+: every Matrix binding of a player: ``matrixId``, ``serverId`` (where it was made)
        and ``scope`` ("*" = valid on every server, else the server it is valid on)."""
        folded = player_name.casefold()
        return [{"matrixId": b.matrix_id, "serverId": b.server_id, "scope": b.scope_id}
                for b in self._module.database.all_bindings() if b.player_id.casefold() == folded]

    def binding_for_player(self, server_id: str, player_name: str) -> str | None:
        """The Matrix ID bound to ``player_name`` on that server, if any."""
        binding = self._module.database.get_binding_by_player(player_name, server_id)
        return binding.matrix_id if binding is not None else None

    async def request(
        self, server_id: str, action: str, data: dict[str, Any], timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Asks the plugin of ``server_id`` to run ``action`` and returns its
        answer. Raises PluginRequestError when the server is not connected,
        its plugin is too old, the action fails or it times out."""
        return await self._module.plugin_request(server_id, action, data, timeout)
