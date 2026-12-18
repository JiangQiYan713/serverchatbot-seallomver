"""The leaderboard widget: web rankings other modules provide (jcoin's coin ranking), the boards
ajLeaderboards keeps on a server and Parkour's course times; the top entries of each, where the
signed-in player stands, and the full list page by page (2.8.0)."""
from __future__ import annotations

import re
import time
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session, rank

PLUGIN = "ajLeaderboards"
PARKOUR = "Parkour"
SOURCES = ("ajlb", "parkour", "web", "combo")   # combo: 多服运算排行榜 (2.10.0)
PAGE_SIZE = 10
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

    def _leaderboard_servers(self, session: Session | None = None) -> list[dict[str, Any]]:
        """Every game server (a proxy runs neither ajLeaderboards nor Parkour) and what it has.
        ``ops``: the session is OP there, so it may see why a board is missing (运维提示)."""
        result = []
        for s in self.data_servers():
            if s.get("role") == "proxy":
                continue
            integrations = s.get("integrations") or {}
            result.append({"id": s["serverId"], "name": s["displayName"], "ajlb": bool(integrations.get(PLUGIN)),
                           "parkour": bool(integrations.get(PARKOUR)),
                           "ops": bool(session is not None and session.server_op(s["serverId"]))})
        return result

    def _follow_entries(self, raw: Any) -> list[dict[str, str]]:
        """Saved follows: {source, server, board}; entries from before 2.8.0 have no source (ajlb)."""
        follow = []
        for item in raw if isinstance(raw, list) else []:
            if isinstance(item, dict) and item.get("board"):
                source = item.get("source") if item.get("source") in SOURCES else "ajlb"
                follow.append({"source": source, "server": "" if source in ("web", "combo") else str(item.get("server", "")),
                               "board": str(item["board"])})
        return follow

    async def _widget_leaderboard(self, session: Session) -> dict[str, Any]:
        servers = self._leaderboard_servers(session)
        follow = [] if session.guest else self._follow_entries(self.store.settings(session.name).get("leaderboardFollow"))
        web_boards = [{"board": b["board"], "label": b["label"], "description": b.get("description", "")}
                      for b in await self._web_boards(session)]
        combo = [{"board": str(b["id"]), "label": b["label"], "description": b["description"]}
                 for b in self.store.combo_boards()]
        return {"servers": servers, "web": web_boards, "types": TYPES, "top": self.options.leaderboards_top,
                "combo": combo, "comboCreate": session.owner or bool(session.ops and not session.guest),
                "follow": follow, "pageSize": PAGE_SIZE,
                "signedIn": rank(session.role) >= rank("player"), "name": session.name,
                # labels are per board on each server: OPs of that server rename them
                "renameServers": sorted(s["id"] for s in servers if s["ops"])}

    async def _web_boards(self, session: Session) -> list[dict[str, Any]]:
        """Rankings other modules give (an extension's ``leaderboards(viewer)``): full rows each."""
        from ..ext.registry import Viewer

        viewer = Viewer(session.name, session.role, bool(session.guest), "", frozenset(session.ops), frozenset())
        boards: list[dict[str, Any]] = []
        for extension in self.website_api.extensions():
            method = getattr(extension, "leaderboards", None)
            if method is None:
                continue
            try:
                for board in await method(viewer) or []:
                    if isinstance(board, dict) and board.get("board"):
                        boards.append({"board": f"{extension.name}:{board['board']}", "label": str(board.get("label") or board["board"]),
                                       "description": str(board.get("description", "")),
                                       "rows": [r for r in board.get("rows") or [] if isinstance(r, dict)]})
            except Exception:  # noqa: BLE001 - one module must not break the widget
                from ..core.http import LOGGER
                LOGGER.exception("扩展 %s 的排行榜读取失败", extension.name)
        return boards

    def _require_leaderboards(self, session: Session) -> None:
        tier = self.leaderboard_tier()
        if tier is None or rank(session.role) < rank(tier):
            raise ApiError(404, "没有这个组件")

    async def web_leaderboards(self, request: web.Request) -> web.StreamResponse:
        """GET: the web rankings, the top entries of each and the player's own row."""
        session = await self._refresh_role(self._require(request))
        self._require_leaderboards(session)
        me = session.name.casefold() if rank(session.role) >= rank("player") else ""
        boards = []
        for board in await self._web_boards(session):
            rows = [self._leaderboard_row(r) for r in board["rows"]]
            mine = next((r for r in rows if me and r["name"].casefold() == me), None)
            boards.append({"board": board["board"], "label": board["label"], "description": board["description"],
                           "top": [r for r in rows if not r["excluded"]][:self.options.leaderboards_top],
                           "me": mine, "error": None, "total": len(rows)})
        return web.json_response({"boards": boards, "updated": int(time.time() * 1000)})

    async def parkour_leaderboards(self, request: web.Request) -> web.StreamResponse:
        """GET ?server=: Parkour's courses there, the best times on each and the player's place."""
        session = await self._refresh_role(self._require(request))
        self._require_leaderboards(session)
        server = self.server_for(request.query.get("server"), PARKOUR)
        player = session.name if rank(session.role) >= rank("player") else ""
        key = f"parkour\n{server['serverId']}\n{player.casefold()}"
        cache = self._leaderboard_cache
        cached = cache.get(key)
        if cached and time.time() - cached[0] < self.options.leaderboards_cache_seconds and request.query.get("refresh") != "1":
            data = cached[1]
        else:
            try:
                data = await self._request(server["serverId"], "web.parkour",
                                           {"player": player, "top": self.options.leaderboards_top}, timeout=20)
            except ApiError as error:
                if "未知请求" in str(error):
                    raise ApiError(409, "读取跑酷排行需要这台服务器的 MatrixChatBridge 插件 2.8.0 或更新") from error
                raise
            if len(cache) >= CACHE_LIMIT:
                cache.clear()
            cache[key] = (time.time(), data)
        view = self._leaderboard_view(server, {**data, "type": "alltime"}, cached_at=cache[key][0], hide=False)
        return web.json_response(view)

    async def leaderboard_page(self, request: web.Request) -> web.StreamResponse:
        """GET ?source=&server=&board=&type=&page=: one page (10 rows) of a whole board, for 详细."""
        session = await self._refresh_role(self._require(request))
        self._require_leaderboards(session)
        source = request.query.get("source", "ajlb")
        board = request.query.get("board", "")[:100]
        try:
            page = max(0, min(100000, int(request.query.get("page", "0"))))
        except ValueError:
            page = 0
        if source not in SOURCES or not board:
            raise ApiError(400, "排行榜无效")
        offset = page * PAGE_SIZE
        if source == "web":
            found = next((b for b in await self._web_boards(session) if b["board"] == board), None)
            if found is None:
                raise ApiError(404, "没有这个排行榜")
            rows = [self._leaderboard_row(r) for r in found["rows"]]
            return web.json_response({"rows": rows[offset:offset + PAGE_SIZE], "hasMore": len(rows) > offset + PAGE_SIZE,
                                      "page": page, "total": len(rows)})
        board_type = request.query.get("type", "alltime")
        if source == "combo":
            if board_type not in TYPES or not board.isdigit():
                raise ApiError(400, "排行榜无效")
            return web.json_response(await self.combo_page(int(board), board_type, page))
        if source == "ajlb" and board_type not in TYPES:
            raise ApiError(400, "排行榜周期无效")
        server = self.server_for(request.query.get("server"), PLUGIN if source == "ajlb" else PARKOUR)
        try:
            if source == "ajlb":
                data = await self._request(server["serverId"], "web.leaderboard.page",
                                           {"board": board, "type": board_type, "offset": offset, "limit": PAGE_SIZE}, timeout=20)
            else:
                data = await self._request(server["serverId"], "web.parkour",
                                           {"course": board, "offset": offset, "limit": PAGE_SIZE}, timeout=20)
        except ApiError as error:
            if "未知请求" in str(error):
                raise ApiError(409, "查看完整排行需要这台服务器的 MatrixChatBridge 插件 2.8.0 或更新") from error
            raise
        rows = [self._leaderboard_row(r) for r in data.get("rows") or [] if isinstance(r, dict)]
        return web.json_response({"rows": rows, "hasMore": bool(data.get("hasMore")), "page": page})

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
            source = item.get("source", "ajlb")
            if source not in SOURCES:
                raise ApiError(400, "排行榜来源无效")
            server, board = str(item.get("server", ""))[:64], str(item.get("board", ""))[:100]
            if source in ("web", "combo"):
                server = ""
            if (not server and source not in ("web", "combo")) or not board or (source, server, board) in seen:
                continue
            seen.add((source, server, board))
            follow.append({"source": source, "server": server, "board": board})
        settings = self.store.settings(session.name)
        settings["leaderboardFollow"] = follow
        self.store.save_settings(session.name, settings)
        return web.json_response({"ok": True, "follow": follow})

    async def leaderboards(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request))
        self._require_leaderboards(session)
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

    def _leaderboard_view(self, server: dict[str, Any], data: dict[str, Any], cached_at: float,
                          hide: bool = True) -> dict[str, Any]:
        names = dict(self.options.leaderboards_names)
        web_names = self.store.leaderboard_names()
        hidden = {name.casefold() for name in self.options.leaderboards_hidden} if hide else set()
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
        pretty = str(row.get("pretty") or row.get("value") or "")   # value: web rankings give their own text
        if not pretty and isinstance(score, (int, float)):
            pretty = f"{score:,.0f}" if float(score).is_integer() else f"{score:,.2f}"
        return {"position": int(row.get("position") or 0), "name": str(row.get("name") or "")[:32],
                "uuid": str(row.get("uuid") or ""), "score": score, "value": pretty[:40],
                "time": str(row.get("time") or "")[:40], "excluded": bool(row.get("excluded")),
                **({"deaths": int(row["deaths"])} if isinstance(row.get("deaths"), int) else {})}
