"""多服运算排行榜 (2.10.0): a formula over ajLeaderboards boards of several servers (see formula.py).

Each server's plugin reads its own ajLeaderboards (web.leaderboard.page, the whole board page by
page; offline players included), the website merges the players by game name, works out every
player's result and sorts it itself; nothing is taken from one server's top list, and nothing is
written anywhere. Every server in a formula needs ajLeaderboards with that board, and the same
reset times (time zone, first day of the week) for the periods to match.

A board follows the period chosen in the widget, one result per (board, period). A result older
than ``leaderboards.combo_refresh_seconds`` is worked out again in the background when someone looks
at it (or a coin task checks it); meanwhile the last result is shown with a progress bar. A server
that cannot be read lends its last read rows (marked 旧数据).

Who may create / change / delete one: an owner, or an OP of every server its formula uses (old and
new formula). Everyone who sees the leaderboard widget sees the boards; the formula only when the
board's ``public`` is on (or to its editors), and ``[server:board]`` names only to OPs of that
server: the others read 服务器名·排行榜名.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import Session, rank
from . import display as fmt
from . import formula as fm

TYPES = ("alltime", "hourly", "daily", "weekly", "monthly", "yearly")
# 2.11.0-beta.2: 100, not 500: 500 rows of a plugin before 2.12.0-beta.2 can be over 64 KB, the bot's limit
# for one message, and the bot then closes that server's connection (1009).
FETCH_LIMIT = 100
MAX_ROWS = 50_000
MAX_BOARDS = 50
PAGE_SIZE = 10
PREVIEW_ROWS = 10


def _display(text: str) -> dict[str, Any] | None:
    try:
        return fmt.clean(json.loads(text)) if text else None
    except ValueError:
        return None


def _display_text(display: dict[str, Any] | None) -> str:
    return json.dumps(display, ensure_ascii=False, separators=(",", ":")) if display else ""


class ComboStore:
    TABLES = """
    CREATE TABLE IF NOT EXISTS combo_boards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        label TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        formula TEXT NOT NULL,
        decimals INTEGER NOT NULL DEFAULT 0,
        public INTEGER NOT NULL DEFAULT 0,
        created_by TEXT NOT NULL DEFAULT '',
        updated_by TEXT NOT NULL DEFAULT '',
        updated_at REAL NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS combo_results (
        board_id INTEGER NOT NULL,
        type TEXT NOT NULL,
        computed_at REAL NOT NULL,
        data TEXT NOT NULL,
        PRIMARY KEY (board_id, type)
    );
    CREATE TABLE IF NOT EXISTS combo_sources (
        server_id TEXT NOT NULL,
        board TEXT NOT NULL,
        type TEXT NOT NULL,
        fetched_at REAL NOT NULL,
        data TEXT NOT NULL,
        PRIMARY KEY (server_id, board, type)
    );
    """
    # 2.11.0-beta.2: how the results are shown (JSON, see display.py; '' = a plain number)
    COLUMNS = (("combo_boards", "display", "TEXT NOT NULL DEFAULT ''"),)

    def combo_boards(self) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT id, label, description, formula, decimals, public, created_by, updated_by, updated_at, display "
            "FROM combo_boards ORDER BY id").fetchall()
        return [{"id": r[0], "label": r[1], "description": r[2], "formula": r[3], "decimals": r[4],
                 "public": bool(r[5]), "createdBy": r[6], "updatedBy": r[7], "updatedAt": r[8],
                 "display": _display(r[9])} for r in rows]

    def combo_board(self, board_id: int) -> dict[str, Any] | None:
        return next((b for b in self.combo_boards() if b["id"] == board_id), None)

    def save_combo_board(self, board_id: int | None, values: dict[str, Any], who: str) -> int:
        with self._connection:
            if board_id is None:
                cursor = self._connection.execute(
                    "INSERT INTO combo_boards (label, description, formula, decimals, public, created_by, updated_by, "
                    "updated_at, display) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (values["label"], values["description"], values["formula"], values["decimals"],
                     int(values["public"]), who, who, time.time(), _display_text(values.get("display"))))
                return int(cursor.lastrowid)
            self._connection.execute(
                "UPDATE combo_boards SET label = ?, description = ?, formula = ?, decimals = ?, public = ?, "
                "updated_by = ?, updated_at = ?, display = ? WHERE id = ?",
                (values["label"], values["description"], values["formula"], values["decimals"], int(values["public"]),
                 who, time.time(), _display_text(values.get("display")), board_id))
            self._connection.execute("DELETE FROM combo_results WHERE board_id = ?", (board_id,))
            return board_id

    def delete_combo_board(self, board_id: int) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM combo_boards WHERE id = ?", (board_id,))
            self._connection.execute("DELETE FROM combo_results WHERE board_id = ?", (board_id,))

    def combo_result(self, board_id: int, board_type: str) -> dict[str, Any] | None:
        row = self._connection.execute("SELECT computed_at, data FROM combo_results WHERE board_id = ? AND type = ?",
                                       (board_id, board_type)).fetchone()
        if row is None:
            return None
        try:
            data = json.loads(row[1])
        except ValueError:
            return None
        return {**data, "computedAt": float(row[0])}

    def save_combo_result(self, board_id: int, board_type: str, data: dict[str, Any]) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO combo_results (board_id, type, computed_at, data) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(board_id, type) DO UPDATE SET computed_at = excluded.computed_at, data = excluded.data",
                (board_id, board_type, time.time(), json.dumps(data, ensure_ascii=False, separators=(",", ":"))))

    def combo_source(self, server_id: str, board: str, board_type: str) -> tuple[float, list[list[Any]]] | None:
        row = self._connection.execute(
            "SELECT fetched_at, data FROM combo_sources WHERE server_id = ? AND board = ? AND type = ?",
            (server_id, board, board_type)).fetchone()
        if row is None:
            return None
        try:
            return float(row[0]), json.loads(row[1])
        except ValueError:
            return None

    def save_combo_source(self, server_id: str, board: str, board_type: str, rows: list[list[Any]]) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO combo_sources (server_id, board, type, fetched_at, data) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(server_id, board, type) DO UPDATE SET fetched_at = excluded.fetched_at, data = excluded.data",
                (server_id, board, board_type, time.time(), json.dumps(rows, ensure_ascii=False, separators=(",", ":"))))


class ComboRoutes:
    """/api/leaderboards/combo… and the background work; ``combo_score`` for module_jcoin."""

    # ------------------------------------------------------------ permissions and views

    def _combo_jobs(self) -> dict[tuple[int, str], dict[str, Any]]:
        jobs = getattr(self, "_combo_job_state", None)
        if jobs is None:
            jobs = self._combo_job_state = {}
        return jobs

    @staticmethod
    def combo_can_edit(session: Session, servers: tuple[str, ...] | list[str]) -> bool:
        if session.guest or rank(session.role) < rank("player"):
            return False
        if session.owner:
            return True
        return bool(session.ops) and bool(servers) and all(s in session.ops for s in servers)

    def _server_names(self) -> dict[str, str]:
        names = {s.get("serverId"): s.get("displayName") or s.get("serverId") for s in self._known_servers()}
        names.update({s["serverId"]: s["displayName"] for s in self._servers()})
        return names

    def _combo_view(self, session: Session, board: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
        from .routes import board_label

        try:
            parsed = fm.parse(board["formula"])
            servers, error = parsed.servers, ""
        except fm.FormulaError as problem:
            parsed, servers, error = None, (), str(problem)
        editor = self.combo_can_edit(session, servers) if parsed else session.owner
        view = {"id": board["id"], "board": str(board["id"]), "label": board["label"], "description": board["description"],
                "decimals": board["decimals"], "display": board["display"], "public": board["public"], "servers": [names.get(s, s) for s in servers],
                "canEdit": editor}
        if editor:
            view["formula"] = board["formula"]
            view["serverIds"] = list(servers)
        if parsed is not None and (board["public"] or editor):
            config_names, web_names = dict(self.options.leaderboards_names), self.store.leaderboard_names()

            def label(server: str, name: str) -> str:
                if session.server_op(server):
                    return f"[{server}:{name}]"
                return f"[{names.get(server, server)}·{board_label(name, config_names, web_names)}]"
            view["shown"] = parsed.render(label)
        if error and (editor or session.owner):
            view["error"] = error
        return view

    # ------------------------------------------------------------ work

    def _combo_stale(self, board_id: int, board_type: str) -> bool:
        result = self.store.combo_result(board_id, board_type)
        return result is None or time.time() - result["computedAt"] >= self.options.combo_refresh_seconds

    def combo_refresh(self, board_id: int, board_type: str, force: bool = False) -> bool:
        """Starts working the board out in the background unless that is running or the result is fresh."""
        jobs = self._combo_jobs()
        key = (board_id, board_type)
        if key in jobs or (not force and not self._combo_stale(board_id, board_type)):
            return False
        board = self.store.combo_board(board_id)
        if board is None:
            return False
        jobs[key] = {"phase": "读取", "done": 0, "total": 0, "started": time.time()}
        task = asyncio.ensure_future(self._combo_compute(board, board_type, jobs[key]))
        self._tasks.add(task)

        def finished(done: asyncio.Task[Any]) -> None:
            self._tasks.discard(done)
            jobs.pop(key, None)
            if not done.cancelled() and done.exception() is not None:
                LOGGER.error("多服运算排行榜 %s 运算失败", board_id, exc_info=done.exception())
        task.add_done_callback(finished)
        return True

    async def _combo_fetch(self, server_id: str, board: str, board_type: str, progress: dict[str, Any]) -> list[list[Any]]:
        rows: list[list[Any]] = []
        offset = 0
        while len(rows) < MAX_ROWS:
            data = await self._request(server_id, "web.leaderboard.page",
                                       {"board": board, "type": board_type, "offset": offset, "limit": FETCH_LIMIT},
                                       timeout=60)
            page = [r for r in data.get("rows") or [] if isinstance(r, dict)]
            for row in page:
                score = row.get("score")
                if row.get("name") and isinstance(score, (int, float)) and not isinstance(score, bool):
                    rows.append([str(row["name"])[:32], float(score)])
            progress["rows"] = progress.get("rows", 0) + len(page)
            if not data.get("hasMore") or not page:
                break
            offset += len(page)
        return rows

    async def _combo_compute(self, board: dict[str, Any], board_type: str, progress: dict[str, Any]) -> None:
        parsed = fm.parse(board["formula"])
        connected = {s["serverId"] for s in self.data_servers()}
        progress.update(phase="读取", done=0, total=len(parsed.refs))
        scores: dict[str, dict[tuple[str, str], float]] = {}
        names: dict[str, str] = {}
        sources = []
        for server_id, name in parsed.refs:
            entry: dict[str, Any] = {"server": server_id, "board": name}
            rows: list[list[Any]] | None = None
            if server_id in connected:
                try:
                    rows = await self._combo_fetch(server_id, name, board_type, progress)
                    self.store.save_combo_source(server_id, name, board_type, rows)
                    entry["fetchedAt"] = int(time.time() * 1000)
                except ApiError as error:
                    entry["error"] = str(error)
            else:
                entry["error"] = "服务器没有连接"
            if rows is None:
                saved = self.store.combo_source(server_id, name, board_type)
                if saved is not None:
                    rows = saved[1]
                    entry.update(stale=True, fetchedAt=int(saved[0] * 1000))
            entry["rows"] = len(rows or [])
            sources.append(entry)
            for player, score in rows or []:
                key = str(player).casefold()
                names.setdefault(key, str(player))
                scores.setdefault(key, {})[(server_id, name)] = float(score)
            progress["done"] += 1
        players = list(scores)
        progress.update(phase="运算", done=0, total=len(players))
        results: list[tuple[float, str]] = []
        failed = 0
        for index, key in enumerate(players, start=1):
            value = parsed.evaluate(scores[key])
            if value is None:
                failed += 1
            else:
                results.append((value, names[key]))
            if index % 500 == 0:
                progress["done"] = index
                await asyncio.sleep(0)
        progress["done"] = len(players)
        results.sort(key=lambda item: (-item[0], item[1].casefold()))
        decimals = int(board["decimals"])
        rows = [{"position": position, "name": name, "score": value, "value": fmt.render(value, board["display"], decimals)}
                for position, (value, name) in enumerate(results, start=1)]
        current = self.store.combo_board(board["id"])
        if current is None or current["updatedAt"] != board["updatedAt"]:
            return    # changed or deleted while this ran: the result belongs to the old formula
        self.store.save_combo_result(board["id"], board_type, {"rows": rows, "sources": sources, "failed": failed,
                                                               "players": len(players)})

    # ------------------------------------------------------------ for module_jcoin

    def combo_score(self, board: str, board_type: str, player: str) -> float | None:
        """The player's last worked-out result (None: no board, no result yet or not on it); an old
        result is worked out again in the background."""
        found = self._combo_find(board)
        if found is None or board_type not in TYPES:
            return None
        self.combo_refresh(found["id"], board_type)
        result = self.store.combo_result(found["id"], board_type)
        key = player.casefold()
        for row in (result or {}).get("rows") or []:
            if str(row.get("name", "")).casefold() == key:
                return float(row["score"])
        return None

    def _combo_find(self, board: str) -> dict[str, Any] | None:
        boards = self.store.combo_boards()
        text = str(board).strip().lstrip("#")
        if text.isdigit():
            found = next((b for b in boards if b["id"] == int(text)), None)
            if found is not None:
                return found
        return next((b for b in boards if b["label"].casefold() == text.casefold()), None)

    # ------------------------------------------------------------ routes

    async def combo_list(self, request: web.Request) -> web.StreamResponse:
        """GET ?type=: every board with its top entries, my row, progress and (when allowed) formula."""
        session = await self._refresh_role(self._require(request))
        self._require_leaderboards(session)
        board_type = request.query.get("type", "alltime")
        if board_type not in TYPES:
            raise ApiError(400, "排行榜周期无效")
        me = session.name.casefold() if rank(session.role) >= rank("player") else ""
        names = self._server_names()
        boards = []
        for board in self.store.combo_boards():
            view = self._combo_view(session, board, names)
            if not view.get("error"):
                self.combo_refresh(board["id"], board_type,
                                   force=request.query.get("refresh") == "1" and view["canEdit"])
            result = self.store.combo_result(board["id"], board_type) or {}
            rows = result.get("rows") or []
            view.update(top=rows[:self.options.leaderboards_top],
                        me=next((r for r in rows if me and r["name"].casefold() == me), None),
                        total=len(rows), computedAt=int(result["computedAt"] * 1000) if result.get("computedAt") else None,
                        progress=self._combo_jobs().get((board["id"], board_type)))
            if view["canEdit"]:
                view.update(sources=result.get("sources") or [], failed=result.get("failed", 0))
            elif any(s.get("stale") or s.get("error") for s in result.get("sources") or []):
                view["stale"] = True
            boards.append(view)
        servers = [{"id": s["serverId"], "name": s["displayName"]} for s in self.data_servers("ajLeaderboards")]
        return web.json_response({"boards": boards, "type": board_type, "updated": int(time.time() * 1000),
                                  "canCreate": session.owner or bool(session.ops and not session.guest),
                                  "servers": servers if session.owner or session.ops else []})

    async def combo_page(self, board_id: int, board_type: str, page: int) -> dict[str, Any]:
        result = self.store.combo_result(board_id, board_type) or {}
        rows = result.get("rows") or []
        offset = page * PAGE_SIZE
        return {"rows": rows[offset:offset + PAGE_SIZE], "hasMore": len(rows) > offset + PAGE_SIZE, "page": page,
                "total": len(rows)}

    def _combo_values(self, session: Session, data: dict[str, Any],
                      board_id: int | None = None) -> tuple[dict[str, Any], fm.Formula]:
        label = " ".join(str(data.get("label", "")).split())[:40]
        if not label:
            raise ApiError(400, "请填写排行榜名称")
        if label.lstrip("#").isdigit():
            raise ApiError(400, "排行榜名称不能只是数字（代币任务里的数字表示编号）")
        if any(b["label"].casefold() == label.casefold() and b["id"] != board_id for b in self.store.combo_boards()):
            raise ApiError(400, f"已经有叫“{label}”的多服运算排行榜了（代币任务按名称找排行榜，名称不能重复）")
        try:
            parsed = fm.parse(str(data.get("formula", "")))
        except fm.FormulaError as error:
            raise ApiError(400, str(error)) from error
        decimals = data.get("decimals", 0)
        if isinstance(decimals, bool) or not isinstance(decimals, int) or not 0 <= decimals <= 6:
            raise ApiError(400, "保留小数位数是 0–6")
        try:
            display = fmt.clean(data.get("display"))
        except ValueError as error:
            raise ApiError(400, str(error)) from error
        if not self.combo_can_edit(session, parsed.servers):
            missing = [s for s in parsed.servers if not session.server_op(s)]
            raise ApiError(403, "公式用到的每台服务器你都要有 OP 才能保存" + (f"（没有：{'、'.join(missing)}）" if missing else ""))
        return {"label": label, "description": " ".join(str(data.get("description", "")).split())[:200],
                "formula": parsed.text, "decimals": decimals, "public": bool(data.get("public")), "display": display}, parsed

    async def combo_check(self, request: web.Request) -> web.StreamResponse:
        """POST {formula}: whether it parses, the servers and boards it uses and whether they are there."""
        session = await self._refresh_role(self._require(request, player=True))
        data = await self._json(request)
        try:
            parsed = fm.parse(str(data.get("formula", "")))
        except fm.FormulaError as error:
            return web.json_response({"ok": False, "error": str(error)})
        names = self._server_names()
        with_ajlb = {s["serverId"] for s in self.data_servers("ajLeaderboards")}
        connected = {s["serverId"] for s in self.data_servers()}
        refs = []
        for server, board in parsed.refs:
            state = "ok" if server in with_ajlb else "no_ajlb" if server in connected else \
                "offline" if server in names else "unknown"
            refs.append({"server": server, "serverName": names.get(server, server), "board": board, "state": state,
                         "op": session.server_op(server)})
        can_save = self.combo_can_edit(session, parsed.servers)
        result: dict[str, Any] = {"ok": True, "refs": refs, "canSave": can_save}
        if data.get("preview") and can_save:
            try:
                current = fmt.clean(data.get("display"))
            except ValueError:
                current = None
            result["preview"] = await self._combo_preview(parsed, names, current)
        return web.json_response(result)

    async def _combo_preview(self, parsed: fm.Formula, names: dict[str, str],
                             current: dict[str, Any] | None) -> dict[str, Any]:
        """2.11.0-beta.2: the formula worked out over the first FETCH_LIMIT rows of each board, with the
        ways the source servers show their scores (for the 显示格式 choice)."""
        with_ajlb = {s["serverId"] for s in self.data_servers("ajLeaderboards")}
        scores: dict[str, dict[tuple[str, str], float]] = {}
        names_seen: dict[str, str] = {}
        sources, formats = [], []
        if current:
            formats.append({"server": "", "board": "", "field": "current", "format": current, "example": ""})
        for server_id, board in parsed.refs:
            entry: dict[str, Any] = {"server": server_id, "serverName": names.get(server_id, server_id), "board": board}
            sources.append(entry)
            if server_id not in with_ajlb:
                entry["error"] = "服务器没有连接或没有安装 ajLeaderboards"
                continue
            try:
                data = await self._request(server_id, "web.leaderboard.page",
                                           {"board": board, "type": "alltime", "offset": 0, "limit": FETCH_LIMIT},
                                           timeout=20)
            except ApiError as error:
                entry["error"] = str(error)
                continue
            rows = [r for r in data.get("rows") or [] if isinstance(r, dict) and r.get("name")
                    and isinstance(r.get("score"), (int, float)) and not isinstance(r.get("score"), bool)]
            for row in rows:
                key = str(row["name"]).casefold()
                names_seen.setdefault(key, str(row["name"])[:32])
                scores.setdefault(key, {})[(server_id, board)] = float(row["score"])
            entry["samples"] = [{"name": str(r["name"])[:32], "score": r["score"],
                                 **{f: str(r.get(f) or "")[:60] for f in ("pretty", "formatted", "time")}}
                                for r in rows[:3]]
            for field in ("formatted", "pretty", "time"):
                learned = fmt.learn([(r["score"], str(r.get(field) or "")) for r in rows[:50]])
                if learned and all(learned != f["format"] for f in formats):
                    formats.append({"server": server_id, "serverName": entry["serverName"], "board": board,
                                    "field": field, "format": learned, "example": str(rows[0].get(field) or "")[:60]})
        results, failed = [], 0
        for key, values in scores.items():
            value = parsed.evaluate(values)
            if value is None:
                failed += 1
            else:
                results.append((value, names_seen[key]))
        results.sort(key=lambda item: (-item[0], item[1].casefold()))
        top = results[:PREVIEW_ROWS]
        for option in formats:
            option["values"] = [fmt.render(value, option["format"], 0) for value, _ in top]
        return {"rows": [{"position": i, "name": name, "score": value} for i, (value, name) in enumerate(top, start=1)],
                "players": len(results), "failed": failed, "sources": sources, "formats": formats,
                "limit": FETCH_LIMIT}

    async def combo_create(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        self._require_leaderboards(session)
        if len(self.store.combo_boards()) >= MAX_BOARDS:
            raise ApiError(400, f"最多 {MAX_BOARDS} 个多服运算排行榜")
        values, _parsed = self._combo_values(session, await self._json(request))
        board_id = self.store.save_combo_board(None, values, session.name)
        self.store.audit(session.name, session.role, "leaderboard.combo.create", ip=self.client_ip(request),
                         detail={"id": board_id, "label": values["label"], "formula": values["formula"]})
        return web.json_response({"ok": True, "id": board_id})

    def _combo_existing(self, session: Session, request: web.Request) -> dict[str, Any]:
        try:
            board = self.store.combo_board(int(request.match_info["id"]))
        except ValueError:
            board = None
        if board is None:
            raise ApiError(404, "没有这个排行榜")
        try:
            servers = fm.parse(board["formula"]).servers
        except fm.FormulaError:
            servers = ()
        if not (session.owner or (servers and self.combo_can_edit(session, servers))):
            raise ApiError(403, "这个排行榜用到的每台服务器你都要有 OP 才能修改")
        return board

    async def combo_update(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        board = self._combo_existing(session, request)
        values, _parsed = self._combo_values(session, await self._json(request), board["id"])
        self.store.save_combo_board(board["id"], values, session.name)
        self.store.audit(session.name, session.role, "leaderboard.combo.update", ip=self.client_ip(request),
                         detail={"id": board["id"], "label": values["label"], "formula": values["formula"]})
        return web.json_response({"ok": True, "id": board["id"]})

    async def combo_delete(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        board = self._combo_existing(session, request)
        self.store.delete_combo_board(board["id"])
        self.store.audit(session.name, session.role, "leaderboard.combo.delete", ip=self.client_ip(request),
                         detail={"id": board["id"], "label": board["label"], "formula": board["formula"]})
        return web.json_response({"ok": True})
