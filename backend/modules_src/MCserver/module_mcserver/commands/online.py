"""#list and #online (online players, online-time board)."""
from __future__ import annotations

import asyncio
import io
import math
import time
import uuid
from typing import Any

from nio import UploadResponse

from app.matrix.mentions import (
    multiline_text_content,
)

from ..core.shared import (
    LOGGER,
    PendingOnlineBoard,
    PingSample,
)
from .online_board import BoardPlayer, BoardServer, render_online_board


class OnlineCommands:
    """#list and #online (online players, online-time board)."""

    async def _request_online_players(self, requester: str) -> None:
        # A proxy answers for all of its sub-servers; they are not asked themselves (1.7.0).
        targets = self._connected_servers_in_group(self.context.relay_group)
        if not targets:
            await self._send_user_notice(requester, "目前没有 Minecraft 服务器连接到总线。")
            return
        now = time.monotonic()
        self.online_query_threads = {
            request_id: item
            for request_id, item in self.online_query_threads.items()
            if item[1] > now
        }
        thread_target = self.command_thread.get()
        for server_id, websocket in list(targets.items()):
            request_id = str(uuid.uuid4())
            if thread_target is not None:
                self.online_query_threads[request_id] = (
                    thread_target,
                    now + 60,
                )
            await self._send_to_server(
                server_id,
                websocket,
                "query_list_request",
                {"requester": requester},
                message_id=request_id,
            )
        LOGGER.info("已向 %d 台服务器下发在线玩家查询", len(targets))

    async def _request_online_board(self, requester: str) -> None:
        now = time.monotonic()
        self.expired_board_queries = {
            request_id: expiry for request_id, expiry in self.expired_board_queries.items()
            if expiry > now
        }
        if now - self.board_last_request.get(requester, -1e9) < 15:
            await self._send_user_notice(requester, "⏳ 在线榜每 15 秒可查询一次。")
            return
        self.board_last_request[requester] = now
        servers = self.database.all_servers()
        # Proxies are left out: the board needs each sub-server's own data (1.7.0).
        servers = [server for server in servers if not self._is_proxy(server.server_id)]
        targets = {
            server.server_id: self.servers[server.server_id]
            for server in servers
            if server.enabled and server.server_id in self.servers
        }
        pending = PendingOnlineBoard(set(targets))
        try:
            for server_id, websocket in targets.items():
                request_id = str(uuid.uuid4())
                self.board_queries[request_id] = (pending, server_id)
                await self._send_to_server(
                    server_id, websocket, "query_list_request",
                    {"requester": requester, "includeLeaderboard": True},
                    message_id=request_id,
                )
            if targets:
                try:
                    await asyncio.wait_for(pending.complete.wait(), timeout=5)
                except TimeoutError:
                    LOGGER.info("在线榜查询超时，已收到 %d/%d 台回复", len(pending.results), len(targets))
            entries = [
                BoardServer(
                    server.server_id, server.display_name,
                    "disabled" if not server.enabled else (
                        "online" if server.server_id in pending.results else "offline"
                    ),
                    *(pending.results.get(server.server_id, (0, ()))),
                )
                for server in servers
            ]
            png, width, height = await asyncio.to_thread(render_online_board, entries)
            response, _ = await asyncio.wait_for(
                self.matrix_client.upload(
                    io.BytesIO(png), content_type="image/png",
                    filename="server-online-board.png", filesize=len(png),
                ),
                timeout=20,
            )
            if not isinstance(response, UploadResponse):
                raise RuntimeError(f"上传在线榜失败: {response}")
            await self._send_room_content({
                "msgtype": "m.image", "body": "服务器在线榜.png",
                "url": response.content_uri,
                "info": {"mimetype": "image/png", "size": len(png), "w": width, "h": height},
            })
        except Exception:
            self.board_last_request.pop(requester, None)
            LOGGER.exception("生成或发送在线榜失败")
            await self._send_user_notice(requester, "⚠️ 在线榜暂时生成失败，请稍后重试。")
        finally:
            for request_id, item in self.board_queries.items():
                if item[0] is pending:
                    self.expired_board_queries[request_id] = time.monotonic() + 120
            self.board_queries = {
                request_id: item for request_id, item in self.board_queries.items()
                if item[0] is not pending
            }

    async def _send_online_player_response(
        self, server_id: str, payload: dict[str, Any], message_id: str
    ) -> None:
        raw_players = payload.get("playerList", [])
        players = [str(player) for player in raw_players] if isinstance(raw_players, list) else []
        online_count = int(payload.get("onlineCount", len(players)))
        groups = payload.get("servers")
        if isinstance(groups, dict) and self._is_proxy(server_id):
            # A proxy: players per sub-server (1.7.0)
            lines = []
            for name, members in groups.items():
                members = [str(p) for p in members] if isinstance(members, list) else []
                label = self._sub_label(server_id, str(name))
                lines.append(f"🎮 [{label}] 在线玩家" + (f"（{len(members)} 人）" if members else "")
                             + "\n" + ("\n".join(f"• {p}" for p in members) if members else "• 当前无人在线"))
            body = "\n".join(lines) or "🎮 当前无人在线"
        elif online_count == 0:
            server = self.database.get_server(server_id)
            label = server.display_name if server else server_id
            body = f"🎮 [{label}] 在线玩家\n• 当前无人在线"
        else:
            server = self.database.get_server(server_id)
            label = server.display_name if server else server_id
            body = f"🎮 [{label}] 在线玩家（{online_count} 人）\n" + "\n".join(
                f"• {player}" for player in players
            )
        request_id = str(payload.get("requestId", ""))
        ping_item = self.ping_queries.pop(request_id, None)
        if ping_item is not None:
            expected_server_id, sent_at, future = ping_item
            if expected_server_id == server_id and not future.done():
                reported_pings: dict[str, int] = {}
                raw_details = payload.get("playerDetails", [])
                if isinstance(raw_details, list):
                    for detail in raw_details:
                        if not isinstance(detail, dict):
                            continue
                        name = detail.get("name")
                        ping_ms = detail.get("pingMs")
                        if isinstance(name, str) and isinstance(ping_ms, int) and not isinstance(ping_ms, bool):
                            reported_pings[name.casefold()] = max(0, ping_ms)
                def metric(name: str) -> float | None:
                    value = payload.get(name)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        number = float(value)
                        if math.isfinite(number) and number >= 0:
                            return number
                    return None
                future.set_result(PingSample(
                    max(0, round((time.monotonic() - sent_at) * 1000)),
                    online_count,
                    tuple((name, reported_pings.get(name.casefold())) for name in players),
                    metric("tps1m"),
                    metric("mspt"),
                ))
            return
        if request_id in self.expired_ping_queries:
            self.expired_ping_queries.pop(request_id, None)
            return
        if request_id in self.expired_board_queries:
            self.expired_board_queries.pop(request_id, None)
            return
        board_item = self.board_queries.pop(request_id, None)
        if board_item is not None:
            pending, expected_server_id = board_item
            if expected_server_id == server_id:
                board_players = []
                raw_leaderboard = payload.get("leaderboardPlayers", [])
                if isinstance(raw_leaderboard, list):
                    for detail in raw_leaderboard:
                        if not isinstance(detail, dict):
                            continue
                        name = detail.get("name")
                        seconds = detail.get("totalPlaySeconds")
                        online = detail.get("online")
                        if (
                            not isinstance(name, str) or not name.strip()
                            or not isinstance(seconds, int) or isinstance(seconds, bool)
                        ):
                            continue
                        avatar = self.database.get_player_avatar(name)
                        board_players.append(BoardPlayer(
                            name.strip(), max(0, seconds), online is True,
                            avatar.local_path if avatar and avatar.local_path else None,
                        ))
                # Backward compatibility: old plugins can still produce a board,
                # but their current player list is not mislabeled as cumulative time.
                if not board_players:
                    for name in players:
                        avatar = self.database.get_player_avatar(name)
                        board_players.append(BoardPlayer(
                            name, None, True,
                            avatar.local_path if avatar and avatar.local_path else None,
                        ))
                pending.results[server_id] = (online_count, tuple(board_players))
                if pending.expected.issubset(pending.results):
                    pending.complete.set()
            return
        thread_item = self.online_query_threads.pop(request_id, None)
        thread_target = thread_item[0] if thread_item is not None else None
        await self._send_room_content(
            multiline_text_content(body),
            transaction_id=message_id,
            thread_root_event_id=(
                thread_target.root_event_id if thread_target is not None else None
            ),
            reply_to_event_id=(
                thread_target.reply_to_event_id if thread_target is not None else None
            ),
        )
