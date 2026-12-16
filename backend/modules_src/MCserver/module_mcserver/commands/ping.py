"""#ping latency / TPS / MSPT."""
from __future__ import annotations

import asyncio
import time
import uuid

from ..core.shared import (
    PING_QUERY_TIMEOUT_SECONDS,
    PingSample,
)


class PingCommand:
    """#ping latency / TPS / MSPT."""

    async def _send_ping_status(self, requester: str) -> None:
        servers = self.database.all_servers()
        enabled_servers = [server for server in servers if server.enabled and not self._is_proxy(server.server_id)]
        now = time.monotonic()
        self.expired_ping_queries = {
            request_id: expiry for request_id, expiry in self.expired_ping_queries.items()
            if expiry > now
        }
        requests: dict[str, tuple[str, asyncio.Future[PingSample]]] = {}
        try:
            for server in enabled_servers:
                websocket = self.servers.get(server.server_id)
                if websocket is None:
                    continue
                request_id = str(uuid.uuid4())
                future: asyncio.Future[PingSample] = asyncio.get_running_loop().create_future()
                self.ping_queries[request_id] = (
                    server.server_id, time.monotonic(), future,
                )
                requests[server.server_id] = (request_id, future)
                await self._send_to_server(
                    server.server_id, websocket, "query_list_request",
                    {"requester": requester}, message_id=request_id,
                )
            if requests:
                await asyncio.wait(
                    [future for _, future in requests.values()],
                    timeout=PING_QUERY_TIMEOUT_SECONDS,
                )
        finally:
            for server_id, (request_id, future) in requests.items():
                if not future.done():
                    self.expired_ping_queries[request_id] = time.monotonic() + 120
                self.ping_queries.pop(request_id, None)
        connected_count = sum(
            server.server_id in self.servers for server in enabled_servers
        )
        lines = [
            "🏓 MatrixChatBridge 实时状态",
            "机器人后台：正常",
            "Matrix 连接：正常（本指令已实时收到并处理）",
            f"WebSocket：监听端口 {self.settings.ws_port}，路径 /minecraft",
            f"Minecraft：{connected_count}/{len(enabled_servers)} 台已启用服务器在线",
            "延迟说明：机器人↔插件为本次查询往返耗时；玩家→服务器为游戏端报告的 ping",
        ]
        if not servers:
            lines.append("• 尚未登记任何服务器")
        else:
            lines.append("【服务器连接】")
            for server in servers:
                if not server.enabled:
                    state = "已禁用"
                elif server.server_id in self.servers:
                    state = "连接正常"
                else:
                    state = "连接异常或未连接"
                lines.append(
                    f"• {server.server_id} / {server.display_name} / {state} / "
                    f"最后连接 {server.last_seen or '-'}"
                )
                item = requests.get(server.server_id)
                if not server.enabled:
                    lines.append("  机器人↔插件：已禁用；玩家→服务器：不可用")
                elif item is None:
                    lines.append("  机器人↔插件：未连接；玩家→服务器：不可用")
                elif not item[1].done():
                    lines.append(
                        f"  机器人↔插件：查询超时（>{PING_QUERY_TIMEOUT_SECONDS * 1000:.0f} ms）；"
                        "玩家→服务器：不可用"
                    )
                else:
                    sample = item[1].result()
                    lines.append(f"  机器人↔插件：{sample.round_trip_ms} ms")
                    tps = f"{sample.tps_1m:.2f}" if sample.tps_1m is not None else "未提供"
                    mspt = f"{sample.mspt:.2f} ms" if sample.mspt is not None else "未提供"
                    lines.append(f"  服务器性能：TPS(1分钟) {tps} / MSPT {mspt}")
                    if sample.online_count == 0:
                        lines.append("  玩家→服务器：当前无人在线")
                    elif not sample.players:
                        lines.append("  玩家→服务器：插件未提供玩家列表")
                    else:
                        lines.append("  玩家→服务器：")
                        for player_name, ping_ms in sample.players:
                            value = f"{ping_ms} ms" if ping_ms is not None else "未提供"
                            lines.append(f"    {player_name}：{value}")
        await self._send_user_notice(requester, "\n".join(lines))
