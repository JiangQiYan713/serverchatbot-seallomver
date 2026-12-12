"""The leaderboard widget: the boards ajLeaderboards keeps on a server, the
top entries of each and where the signed-in player stands."""
from __future__ import annotations

import re
import time
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session, rank

PLUGIN = "ajLeaderboards"
TYPES = {"alltime": "总榜", "hourly": "本小时", "daily": "今天", "weekly": "本周", "monthly": "本月", "yearly": "今年"}
CACHE_LIMIT = 256

# Names for boards made from common PlaceholderAPI variables (ajLeaderboards
# names a board after its placeholder without the % signs).
KNOWN_BOARDS = {
    "statistic_player_kills": "击杀玩家", "statistic_mob_kills": "击杀生物", "statistic_deaths": "死亡次数",
    "statistic_time_played": "在线时长", "statistic_play_one_minute": "在线时长", "statistic_hours_played": "在线时长",
    "statistic_minutes_played": "在线时长", "statistic_seconds_played": "在线时长", "statistic_days_played": "在线时长",
    "statistic_jump": "跳跃次数", "statistic_walk_one_cm": "行走距离", "statistic_sprint_one_cm": "疾跑距离",
    "statistic_fly_one_cm": "飞行距离", "statistic_mine_block": "挖掘方块", "statistic_blocks_broken": "挖掘方块",
    "statistic_blocks_placed": "放置方块", "statistic_use_item": "使用物品", "statistic_fish_caught": "钓鱼次数",
    "statistic_animals_bred": "繁殖动物", "statistic_damage_dealt": "造成伤害", "statistic_damage_taken": "受到伤害",
    "statistic_leave_game": "退出游戏次数", "statistic_traded_with_villager": "村民交易", "statistic_raid_win": "袭击胜利",
    "vault_eco_balance": "余额", "vault_eco_balance_fixed": "余额", "xconomy_balance": "余额",
    "xconomy_balance_value": "余额", "cmi_user_balance": "余额", "essentials_balance": "余额",
    "playerpoints_points": "点券", "player_level": "等级", "player_total_exp": "总经验",
    "mcmmo_power_level": "mcMMO 总等级", "jobsr_user_total_levels": "职业总等级",
    "residence_user_amount": "领地数量", "authme_is_registered": "已注册",
}


def board_label(board: str, names: dict[str, str], web_names: dict[str, str] | None = None) -> str:
    """Name an OP gave on the website > leaderboards.names in the config >
    built-in names of common placeholders > the board's own name."""
    if web_names and board.casefold() in web_names:
        return web_names[board.casefold()]
    if board in names:
        return names[board]
    key = board.lower()
    if key in KNOWN_BOARDS:
        return KNOWN_BOARDS[key]
    stripped = re.sub(r"_(fixed|formatted|raw|value)$", "", key)
    return KNOWN_BOARDS.get(stripped, board)


class LeaderboardRoutes:
    """/api/widget/leaderboard and GET /api/leaderboards?server=&type=."""

    def leaderboard_tier(self) -> str | None:
        """Lowest role that sees the widget, or None when it is turned off."""
        if not self.options.leaderboards_enabled:
            return None
        return "guest" if self.options.leaderboards_guests else "player"

    def _leaderboard_servers(self) -> list[dict[str, Any]]:
        return [{"id": s["serverId"], "name": s["displayName"]} for s in self.data_servers(PLUGIN)]

    async def _widget_leaderboard(self, session: Session) -> dict[str, Any]:
        servers = self._leaderboard_servers()
        if not servers:
            raise ApiError(503, f"没有已连接的服务器装有 {PLUGIN}")
        follow = [] if session.guest else self.store.settings(session.name).get("leaderboardFollow") or []
        return {"servers": servers, "types": TYPES, "top": self.options.leaderboards_top, "follow": follow,
                "signedIn": rank(session.role) >= rank("player"), "name": session.name,
                # labels are per board on each server: OPs of that server rename them
                "renameServers": sorted(s["id"] for s in servers if session.server_op(s["id"]))}

    async def rename_leaderboard(self, request: web.Request) -> web.StreamResponse:
        """OP: {"board": "...", "label": "..."}; an empty label goes back to the automatic name."""
        session = await self._refresh_role(self._require(request, player=True))
        if self.leaderboard_tier() is None:
            raise ApiError(404, "没有这个组件")
        data = await self._json(request)
        server = self.server_for(str(data.get("server", "")) or None, PLUGIN)
        self.require_server_op(session, server["serverId"])
        board = str(data.get("board", "")).strip()
        label = " ".join(str(data.get("label", "")).split())[:40]
        if not board or len(board) > 100:
            raise ApiError(400, "排行榜名称无效")
        self.store.set_leaderboard_name(board, label)
        self.store.audit(session.name, session.role, "leaderboard.rename", ip=self.client_ip(request),
                         detail={"board": board, "label": label})
        return web.json_response({"ok": True, "label": board_label(board, dict(self.options.leaderboards_names),
                                                                    self.store.leaderboard_names())})

    async def follow_leaderboards(self, request: web.Request) -> web.StreamResponse:
        """PUT {"follow": [{"server", "board"}, …]}: the boards this account watches, in order
        (排行榜组件 → 设置排行榜查看; synced with the account, guests keep it in the browser)."""
        session = self._require(request, player=True)
        raw = (await self._json(request)).get("follow")
        if not isinstance(raw, list) or len(raw) > 50:
            raise ApiError(400, "最多关注 50 个排行榜")
        follow, seen = [], set()
        for item in raw:
            if not isinstance(item, dict):
                raise ApiError(400, "格式错误")
            server, board = str(item.get("server", ""))[:64], str(item.get("board", ""))[:100]
            if not server or not board or (server, board) in seen:
                continue
            seen.add((server, board))
            follow.append({"server": server, "board": board})
        settings = self.store.settings(session.name)
        settings["leaderboardFollow"] = follow
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True, "follow": follow})

    async def leaderboards(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request))
        tier = self.leaderboard_tier()
        if tier is None or rank(session.role) < rank(tier):
            raise ApiError(404, "没有这个组件")
        board_type = request.query.get("type", "alltime")
        if board_type not in TYPES:
            raise ApiError(400, "排行榜周期无效")
        server = self.server_for(request.query.get("server"), PLUGIN)
        player = session.name if rank(session.role) >= rank("player") else ""
        key = f"{server['serverId']}\n{board_type}\n{player.casefold()}"
        cache = self._leaderboard_cache
        cached = cache.get(key)
        ttl = self.options.leaderboards_cache_seconds
        if cached and time.time() - cached[0] < ttl and request.query.get("refresh") != "1":
            data = cached[1]
        else:
            data = await self._request(server["serverId"], "web.leaderboards",
                                       {"player": player, "type": board_type, "top": self.options.leaderboards_top},
                                       timeout=20)
            if len(cache) >= CACHE_LIMIT:
                cache.clear()
            cache[key] = (time.time(), data)
        return web.json_response(self._leaderboard_view(server, data, cached_at=cache[key][0]))

    def _leaderboard_view(self, server: dict[str, Any], data: dict[str, Any], cached_at: float) -> dict[str, Any]:
        names = dict(self.options.leaderboards_names)
        web_names = self.store.leaderboard_names()
        hidden = {name.casefold() for name in self.options.leaderboards_hidden}
        boards = []
        for board in data.get("boards") or []:
            if not isinstance(board, dict) or str(board.get("board", "")).casefold() in hidden:
                continue
            name = str(board.get("board", ""))
            boards.append({
                "board": name, "label": board_label(name, names, web_names),
                "top": [self._leaderboard_row(row) for row in board.get("top") or [] if isinstance(row, dict)],
                "me": self._leaderboard_row(board["me"]) if isinstance(board.get("me"), dict) else None,
                "error": str(board.get("error", "")) or None,
            })
        return {"server": {"id": server["serverId"], "name": server["displayName"]},
                "type": data.get("type", "alltime"), "boards": boards, "updated": int(cached_at * 1000),
                "plugin": data.get("plugin", "")}

    @staticmethod
    def _leaderboard_row(row: dict[str, Any]) -> dict[str, Any]:
        score = row.get("score")
        pretty = str(row.get("pretty") or "")
        if not pretty and isinstance(score, (int, float)):
            pretty = f"{score:,.0f}" if float(score).is_integer() else f"{score:,.2f}"
        return {"position": int(row.get("position") or 0), "name": str(row.get("name") or "")[:32],
                "uuid": str(row.get("uuid") or ""), "score": score, "value": pretty[:40],
                "time": str(row.get("time") or "")[:40]}
