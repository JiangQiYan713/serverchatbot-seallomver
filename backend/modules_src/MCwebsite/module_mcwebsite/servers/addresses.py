"""服务器概况: the address players connect with (2.11.0-beta.7), shown under a BungeeCord proxy or a server that
is not behind one, click to copy. Set in the widget by the owner, or by a player who is OP of that server (for a
proxy: OP of every sub-server of it that has the plugin). Kept in website.db."""
from __future__ import annotations

import re
import time
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session

# host or IPv4 / [IPv6], optional :port; nothing that could be markup or a URL with a path
ADDRESS = re.compile(r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*"
                     r"|\[[0-9A-Fa-f:.]{2,45}\])(?::\d{1,5})?")
MAX_ADDRESS = 100


def clean_address(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > MAX_ADDRESS or not ADDRESS.fullmatch(text):
        raise ApiError(400, "连接地址格式不对：填域名或 IP，可以带端口，例如 mc.example.com 或 1.2.3.4:25565")
    port = re.search(r"(?:^[^\[][^:]*|\]):(\d+)$", text)    # host:port or [IPv6]:port
    if port and not 0 < int(port.group(1)) < 65536:
        raise ApiError(400, "端口要在 1–65535 之间")
    return text


class AddressStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS server_addresses (
        server_id TEXT PRIMARY KEY,
        address TEXT NOT NULL,
        updated_by TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL DEFAULT 0
    );
    """

    def server_addresses(self) -> dict[str, str]:
        return {row[0]: row[1] for row in self._connection.execute("SELECT server_id, address FROM server_addresses")}

    def set_server_address(self, server_id: str, address: str, who: str) -> None:
        with self._connection:
            if address:
                self._connection.execute(
                    "INSERT INTO server_addresses (server_id, address, updated_by, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(server_id) DO UPDATE SET address = excluded.address, updated_by = excluded.updated_by, "
                    "updated_at = excluded.updated_at", (server_id, address, who, time.time()))
            else:
                self._connection.execute("DELETE FROM server_addresses WHERE server_id = ?", (server_id,))


class AddressRoutes:
    def address_targets(self) -> dict[str, list[str]]:
        """Servers that can have an address: proxy id → its sub-servers with the plugin, and every
        connected server that is not behind a proxy → [itself]."""
        networks = self.networks()
        behind = {sub["serverId"] for n in networks for sub in n["servers"] if sub.get("serverId")}
        targets = {n["proxyId"]: [sub["serverId"] for sub in n["servers"] if sub.get("serverId")] for n in networks}
        for server in self.data_servers():
            if server["serverId"] not in behind and server["serverId"] not in targets:
                targets[server["serverId"]] = [server["serverId"]]
        return targets

    @staticmethod
    def can_edit_address(session: Session, ops_of: list[str]) -> bool:
        return session.owner or (bool(ops_of) and all(session.server_op(sid) for sid in ops_of))

    async def put_server_address(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        data = await self._json(request)
        server_id = str(data.get("server") or "")[:64]
        targets = self.address_targets()
        if server_id not in targets:
            raise ApiError(404, "这台服务器不能设置连接地址（只有 BungeeCord 代理和不在代理后面的服务器可以）")
        if not self.can_edit_address(session, targets[server_id]):
            raise ApiError(403, "只有 owner，或者这台服务器（代理：它的所有子服）的 OP 可以修改连接地址")
        address = clean_address(data.get("address"))
        self.store.set_server_address(server_id, address, session.name)
        self.store.audit(session.name, session.role, "servers.address", ip=self.client_ip(request), server=server_id,
                         detail={"address": address})
        return web.json_response({"ok": True, "address": address})
