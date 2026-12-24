"""2.11.0 (module_MCwebsite 2.10.0, module_jcoin 1.6.0): 多服运算排行榜 (formulas over several servers'
ajLeaderboards, worked out and sorted by the website), the jcoin ``combo`` condition and the
服务器性能历史 widget."""
# ruff: noqa: I001
import asyncio
import json
import time
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_jcoin import conditions as jcond
from module_jcoin import health as jhealth
from module_mcwebsite.leaderboards import formula as fm
from module_mcwebsite.leaderboards import display as fmt
from module_perf.metrics import downsample, upgrade

import tests.test_web_roles_owner_social as social_tests

BOARDS = {
    ("survival", "time"): [("Steve", 100), ("Alex", 50), ("Zed", 10)] + [(f"P{i}", 1) for i in range(1200)],
    ("lobby", "time"): [("steve", 30), ("Bob", 5)],
    ("survival", "level"): [("Steve", 3), ("Alex", 1)],
}


def zh_time(seconds: float) -> str:
    """How ajLeaderboards on a Chinese server shows a time score (``time``)."""
    seconds, parts = int(seconds), []
    for size, name in ((86_400, "天"), (3_600, "小时"), (60, "分"), (1, "秒")):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count}{name}")
    return " ".join(parts[:3]) or "0秒"


class FormulaTest(unittest.TestCase):
    def test_display_formats(self) -> None:
        """2.11.0-beta.2: a server's way of showing durations, learned from its rows."""
        ticks = fmt.learn([(694_800 * 20, "§a1w 1d 1h"), (90_061 * 20, "1d 1h 1m 1s"), (59 * 20, "59s")])
        self.assertEqual((20.0, "duration", 4), (ticks["scale"], ticks["kind"], ticks["parts"]))
        self.assertEqual("3w 3d 3h 3m", fmt.render((3 * 694_800 + 3 * 60) * 20, ticks, 0))
        self.assertEqual("0s", fmt.render(0, ticks, 0))
        self.assertEqual("-1h", fmt.render(-3_600 * 20, ticks, 0))
        zh = fmt.learn([(93_600, "1天 2小时"), (120, "2分")])
        self.assertEqual("3天 6小时", fmt.render(3 * 93_600, zh, 0))
        words = fmt.learn([(93_600, "1 day, 2 hours"), (180_000, "2 days, 2 hours"), (60, "1 minute")])
        self.assertEqual(["1 hour", "0 minutes", "2 days, 1 hour"],
                         [fmt.render(v, words, 0) for v in (3_600, 0, 176_400)])
        clock = fmt.learn([(3_723, "1:02:03"), (61, "0:01:01")])
        self.assertEqual("27:00:00", fmt.render(97_200, clock, 0))
        for text in (["1,234", "5"], ["1.2k", "5"], ["Steve", "x"], ["1h 2h", "1h"]):
            self.assertIsNone(fmt.learn([(1_234, text[0]), (5, text[1])]), text)
        self.assertIsNone(fmt.learn([(5, "1h")]))            # 5 is not an hour in any unit
        self.assertEqual(words, fmt.clean(words))
        self.assertIsNone(fmt.clean(None))
        for bad in ({"kind": "duration", "scale": 3, "units": [[1, "s", "s"]]},
                    {"kind": "duration", "scale": 1, "units": [[7, "s", "s"]]},
                    {"kind": "duration", "scale": 1, "units": [[1, "s", "s"], [60, "m", "m"]]},
                    {"kind": "duration", "scale": 1, "units": [[1, "x" * 20, "s"]]}, {"kind": "html"}, "1h"):
            with self.assertRaises(ValueError, msg=bad):
                fmt.clean(bad)
        self.assertEqual("1,234.5", fmt.render(1_234.5, None, 1))

    def test_operators_names_and_errors(self) -> None:
        f = fm.parse("level = [survival:level]\ntime = [survival:time] + [lobby:time]  # 两台服务器\n2 ^ level / time")
        self.assertEqual((("survival", "level"), ("survival", "time"), ("lobby", "time")), f.refs)
        self.assertEqual(("survival", "lobby"), f.servers)
        self.assertEqual(2.0, f.evaluate({("survival", "level"): 3, ("survival", "time"): 3, ("lobby", "time"): 1}))
        self.assertIsNone(f.evaluate({}))                         # 2^0 / 0
        one = lambda text, **scores: fm.parse(text + " + 0 * [a:b]").evaluate({("a", "b"): 1, **scores})  # noqa: E731
        self.assertEqual(120.0, one("5!"))
        self.assertEqual(-4.0, one("-2^2"))
        self.assertEqual(512.0, one("2^3^2"))
        self.assertEqual(0.5, one("2^-1"))
        self.assertEqual(6.0, one("sqrt(16) + abs(-2)"))
        self.assertEqual(1.5, one("3 × 2 ÷ 4"))
        self.assertEqual(3.0, one("max(1, 2, 3)"))
        self.assertIsNone(one("sqrt(-1)"))
        self.assertIsNone(one("171!"))
        self.assertIsNone(one("10 ^ 400"))
        self.assertIsNone(one("2.5!"))
        for bad in ("", "1 + 2", "[a:b] +", "x + [a:b]", "foo(1) + [a:b]", "1 2 + [a:b]", "[a b] + 1",
                    "sqrt = [a:b]", "(([a:b]"):
            with self.assertRaises(fm.FormulaError, msg=bad):
                fm.parse(bad)
        with self.assertRaises(fm.FormulaError):
            fm.parse("+".join(f"[s:b{i}]" for i in range(17)))
        self.assertEqual("1,234.50", fm.format_value(1234.5, 2))
        self.assertEqual("-3", fm.format_value(-3.2, 0))
        self.assertEqual("x = <survival/time>", fm.parse("x = [survival:time]").render(lambda s, b: f"<{s}/{b}>"))

    def test_jcoin_combo_condition(self) -> None:
        rules = jcond.parse("combo 3 weekly >= 100\ncombo 全服在线 > 5")
        self.assertEqual([("combo", "3", "weekly"), ("combo", "全服在线", "alltime")],
                         [(c.kind, c.board, c.period) for c in rules.conditions])
        self.assertEqual([], rules.boards())                      # nothing for the game servers to read
        self.assertEqual([{"need": "module_MCwebsite 2.10.0+", "kind": "module", "for": [
            "第 1 行 多服运算排行 3 weekly >= 100", "第 2 行 多服运算排行 全服在线 alltime > 5"]}], jhealth.needs(rules))
        with self.assertRaises(jcond.ConditionError):
            jcond.parse("combo 3 weekly contains x")

    def test_backend_data_per_module(self) -> None:
        import tempfile
        from pathlib import Path

        from module_perf.backend import BackendSampler
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, size in (("data_MCwebsite", 3 * 1024 * 1024), ("data_console", 1024 * 1024)):
                (root / "DataAndConfig" / name).mkdir(parents=True)
                (root / "DataAndConfig" / name / "x.db").write_bytes(b"0" * size)
            share = root / "DataAndConfig" / "data_MCwebsite" / "web" / "share" / "a"
            share.mkdir(parents=True)
            (share / "f.bin").write_bytes(b"0" * 5 * 1024 * 1024)      # 共享文件: their own line
            (root / "app").mkdir()
            (root / "app" / "main.py").write_bytes(b"0" * 2 * 1024 * 1024)
            data = sorted((root / "DataAndConfig").glob("data_*"))
            sizes = BackendSampler(root, data, [], None, root / "logs")._measure_sizes()
        self.assertEqual((3.0, 5.0, 1.0, 9.0, 2.0), tuple(round(sizes[k], 2) for k in (
            "data:MCwebsite", "data:MCwebsite/share", "data:console", "dataMb", "programMb")))

    def test_downsample(self) -> None:
        samples = [(1000.0 + i, {"tps": 20.0 if i % 2 else 10.0, "pingMax": i}) for i in range(1000)]
        points = downsample(samples, 1000, 2000, points=100)
        self.assertLessEqual(len(points), 101)
        # 2.11.0-beta.7: counts stay whole numbers (no 0.25 players)
        [counted] = downsample([(1000.0, {"players": 1, "mspt": 1}), (1001.0, {"players": 2, "mspt": 2}),
                                (1002.0, {"players": 2, "mspt": 2}), (1003.0, {"players": 2, "mspt": 2})], 1000, 2000, points=1)
        self.assertEqual((2, 1.75), (counted["players"], counted["mspt"]))
        self.assertIsInstance(counted["players"], int)
        self.assertAlmostEqual(15.0, points[3]["tps"])
        self.assertEqual(39, points[3]["pingMax"])                # the highest of its bucket
        cores = [(1000.0 + i, {"mainCore": float(i % 3), "pin:2": 1.0, "core:2": float(i)}) for i in range(10)]
        [point] = downsample(cores, 1000, 2000, points=1)
        self.assertEqual((0.0, 1.0, 4.5), (point["mainCore"], point["pin:2"], point["core:2"]))   # newest, newest, average


class ComboMinecraft(social_tests.SocialMinecraft):
    down: set[str] = set()
    proxy: str = ""       # "" none, "old": a proxy plugin without web.perf, "new": with it

    def servers(self):
        result = super().servers()
        for server in result:
            server["features"] = [*server["features"], "web_perf"]
        if self.proxy:
            result.append({**result[0], "serverId": "bungee", "displayName": "群组服", "role": "proxy",
                           "features": ["module_request", "proxy", *(["web_perf"] if self.proxy == "new" else [])]})
        return result

    def networks(self):
        # the ping in the proxy's status message: stale (see sample_performance), not used any more
        sub = {"name": "surv", "serverId": "survival", "pingMs": 12566, "displayName": "生存服", "onlineCount": 0,
               "pluginOnline": True, "state": "ok", "reachable": True, "pingError": ""}
        return [{"proxyId": "bungee", "displayName": "群组服", "online": True, "software": "BungeeCord", "onlineCount": 0,
                 "servers": [sub]}] if self.proxy else []

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.leaderboard.page":
            if server_id in self.down:
                raise self.RequestError("服务器没有回应")
            rows = BOARDS.get((server_id, data["board"]))
            if rows is None:
                raise self.RequestError("没有这个排行榜：" + data["board"])
            offset, limit = data["offset"], min(500, data["limit"])
            # rows as a plugin before 2.12.0-beta.2 sends them (no size cap of its own)
            page = [{"position": offset + i + 1, "name": n, "uuid": "0" * 8 + "-0000-0000-0000-" + "0" * 12,
                     "score": float(s), "pretty": f"{s:,}", "formatted": f"{s:,}", "time": zh_time(s)}
                    for i, (n, s) in enumerate(rows[offset:offset + limit])]
            reply = {"rows": page, "hasMore": len(rows) > offset + limit}
            # the bot closes the connection on a message over 64 KB (close code 1009)
            message = json.dumps({"type": "module_response", "payload": {"requestId": "x" * 32, "ok": True,
                                                                          "data": reply}}, ensure_ascii=False)
            if len(message.encode()) > 65_536:
                raise self.RequestError("与机器人后台断开: 关闭码 1009")
            return reply
        if action == "web.plugins" and server_id == "bungee":
            return {"server": "BungeeCord git:BungeeCord-Bootstrap:1.21-R0.4", "minecraftVersion": "1.8.x-1.21.x",
                    "proxy": True, "plugins": []}
        if action == "web.perf" and server_id == "bungee":
            return {"players": 3, "serversUp": 1, "serversTotal": 2, "sub:surv": 7, "subPingAvg": 7,
                    "diskTotalGb": 100, "diskUsedGb": 60}           # disk as a 2.12.0-beta.3 plugin sends it
        if action == "web.perf":
            return {"world:world": 1.5, "world:world_nether": 0.25, "diskFreeGb": 40, "core:0": 50, "pin:0": 1,
                    "mainCore": 0,"tps": 19.5 if server_id == "survival" else 20.0, "entities": 300, "cpuProcess": 12.5,
                    "memUsedMb": 2048, "memMaxMb": 4096, "players": 2, "pingAvg": 40, "bogus": "x"}
        return await super().request(server_id, action, data, timeout)


class Website2110Test(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = ComboMinecraft
        self.minecraft.down = set()
        self.minecraft.integrations = {**self.minecraft.integrations, "ajLeaderboards": "2.11.0"}
        # 服务器性能历史: module_perf since module_MCwebsite 2.12.0-beta.1 (started by the website tests)
        from tests.support import module
        self.perf = module(self.core, "perf")

    async def settle(self) -> None:
        for _ in range(200):
            if not self.web.app._combo_jobs():
                return
            await asyncio.sleep(0.01)
        self.fail("运算没有结束")

    async def boards(self, session, board_type="alltime"):
        await self.api(session, "GET", f"/api/leaderboards/combo?type={board_type}")
        await self.settle()
        return {b["label"]: b for b in (await self.api(session, "GET", f"/api/leaderboards/combo?type={board_type}"))["boards"]}

    async def test_combo_boards(self) -> None:
        boss = await self.as_player("boss", elevate=False)      # OP on survival and lobby
        opal = await self.as_player("opal", elevate=False)      # OP on survival only
        steve = await self.as_player("steve")                   # a player
        formula = "total = [survival:time] + [lobby:time]\ntotal - 2"
        # an OP of only one of the servers cannot save it; a player cannot either
        await self.api(opal, "POST", "/api/leaderboards/combo", {"label": "全服在线", "formula": formula}, expect=403)
        await self.api(steve, "POST", "/api/leaderboards/combo", {"label": "全服在线", "formula": formula}, expect=403)
        await self.api(boss, "POST", "/api/leaderboards/combo", {"label": "x", "formula": "1 +"}, expect=400)
        await self.api(boss, "POST", "/api/leaderboards/combo", {"label": "x", "formula": formula, "decimals": 7}, expect=400)
        check = await self.api(boss, "POST", "/api/leaderboards/combo/check", {"formula": formula + " + [nowhere:x]"})
        self.assertEqual(["ok", "ok", "unknown"], [r["state"] for r in check["refs"]])
        created = await self.api(boss, "POST", "/api/leaderboards/combo",
                                 {"label": "全服在线", "formula": formula, "decimals": 1, "description": "两台服务器"})
        board_id = created["id"]
        # names are unique and not a bare number (module_jcoin finds boards by number or name)
        await self.api(boss, "POST", "/api/leaderboards/combo", {"label": "全服在线", "formula": formula}, expect=400)
        await self.api(boss, "POST", "/api/leaderboards/combo", {"label": "2025", "formula": formula}, expect=400)
        # changed while it was being worked out: the result of the old formula is thrown away
        store = self.web.store
        self.assertTrue(self.web.app.combo_refresh(board_id, "weekly", force=True))
        old = store.combo_board(board_id)
        store.save_combo_board(board_id, {"label": "全服在线", "description": "两台服务器", "formula": formula,
                                          "decimals": 1, "public": False}, "boss")
        self.assertNotEqual(old["updatedAt"], store.combo_board(board_id)["updatedAt"])
        await self.settle()
        self.assertIsNone(store.combo_result(board_id, "weekly"))
        # worked out by the website: players merged by name, sorted, every page read (1203 rows on survival)
        mine = (await self.boards(boss))["全服在线"]
        self.assertEqual([("Steve", 128.0, "128.0"), ("Alex", 48.0, "48.0"), ("Zed", 8.0, "8.0")],
                         [(r["name"], r["score"], r["value"]) for r in mine["top"][:3]])
        self.assertEqual(1204, mine["total"])
        self.assertEqual(1203, mine["sources"][0]["rows"])
        self.assertTrue(mine["canEdit"])
        self.assertEqual(formula, mine["formula"])
        self.assertIn("[lobby:time]", mine["shown"])
        # a player sees the result and their place, not the formula (not public)
        theirs = (await self.boards(steve))["全服在线"]
        self.assertEqual({"position": 1, "name": "Steve", "score": 128.0, "value": "128.0"}, theirs["me"])
        self.assertNotIn("formula", theirs)
        self.assertNotIn("shown", theirs)
        self.assertFalse(theirs["canEdit"])
        page = await self.api(steve, "GET", f"/api/leaderboards/page?source=combo&board={board_id}&type=alltime&page=0")
        self.assertEqual((10, True, 1204), (len(page["rows"]), page["hasMore"], page["total"]))
        # public: players read 服务器·排行榜 names, an OP of survival its own [server:board]
        await self.api(boss, "PUT", f"/api/leaderboards/combo/{board_id}",
                       {"label": "全服在线", "formula": formula, "decimals": 0, "public": True, "description": "两台服务器"})
        self.assertIn("[生存服·time] + [登录服·time]", (await self.boards(steve))["全服在线"]["shown"])
        view = (await self.boards(opal))["全服在线"]
        self.assertIn("[survival:time] + [登录服·time]", view["shown"])
        self.assertFalse(view["canEdit"])
        self.assertEqual("128", view["top"][0]["value"])
        await self.api(opal, "PUT", f"/api/leaderboards/combo/{board_id}",
                       {"label": "改名", "formula": "[survival:time]"}, expect=403)
        # following it like any other board
        saved = await self.api(steve, "PUT", "/api/leaderboards/follow",
                               {"follow": [{"source": "combo", "server": "x", "board": str(board_id)}]})
        self.assertEqual([{"source": "combo", "server": "", "board": str(board_id)}], saved["follow"])
        widget = await self.api(steve, "GET", "/api/widget/leaderboard")
        self.assertEqual([{"board": str(board_id), "label": "全服在线", "description": "两台服务器"}], widget["combo"])
        self.assertFalse(widget["comboCreate"])
        # a server that cannot be read lends its last rows
        self.minecraft.down = {"lobby"}
        await self.api(boss, "GET", "/api/leaderboards/combo?type=alltime&refresh=1")
        await self.settle()
        again = (await self.boards(boss))["全服在线"]
        self.assertTrue(again["sources"][1]["stale"])
        self.assertEqual(128.0, again["top"][0]["score"])
        self.assertTrue((await self.boards(steve))["全服在线"]["stale"])
        # module_jcoin reads the results through the website service
        website = self.core.services["website"]
        self.assertEqual(128.0, website.combo_score(str(board_id), "alltime", "STEVE"))
        self.assertEqual(128.0, website.combo_score("全服在线", "alltime", "steve"))
        self.assertIsNone(website.combo_score("nope", "alltime", "steve"))
        self.assertEqual([{"id": board_id, "label": "全服在线"}], website.combo_boards())
        # deleting: the owner of the formula's servers only
        await self.api(opal, "DELETE", f"/api/leaderboards/combo/{board_id}", expect=403)
        await self.api(boss, "DELETE", f"/api/leaderboards/combo/{board_id}")
        self.assertEqual({}, await self.boards(boss))

    async def test_combo_display_preview(self) -> None:
        """2.11.0-beta.2: 检查并预运算 works the formula out over the first rows and offers the source
        servers' way of showing scores; the chosen one is used for the results."""
        boss = await self.as_player("boss", elevate=False)
        opal = await self.as_player("opal", elevate=False)
        formula = "[survival:time] + [lobby:time]"
        check = await self.api(boss, "POST", "/api/leaderboards/combo/check", {"formula": formula, "preview": True})
        preview = check["preview"]
        self.assertEqual([("Steve", 130.0), ("Alex", 50.0), ("Zed", 10.0)],
                         [(r["name"], r["score"]) for r in preview["rows"][:3]])
        self.assertEqual(100, preview["limit"])
        self.assertEqual(["Steve", "Alex", "Zed"], [r["name"] for r in preview["sources"][0]["samples"]])
        timed = next(f for f in preview["formats"] if f["field"] == "time")
        self.assertEqual(("survival", "1分 40秒"), (timed["server"], timed["example"]))
        self.assertEqual(["2分 10秒", "50秒", "10秒"], timed["values"][:3])
        self.assertFalse(any(f["field"] in ("formatted", "pretty") for f in preview["formats"]))  # plain numbers
        # an OP of only some of the servers gets the check, not the preview
        self.assertNotIn("preview", await self.api(opal, "POST", "/api/leaderboards/combo/check",
                                                   {"formula": formula, "preview": True}))
        # a broken format is refused; the chosen one shows the results
        await self.api(boss, "POST", "/api/leaderboards/combo",
                       {"label": "在线", "formula": formula, "display": {"kind": "duration", "scale": 7}}, expect=400)
        created = await self.api(boss, "POST", "/api/leaderboards/combo",
                                 {"label": "在线", "formula": formula, "display": timed["format"]})
        board = (await self.boards(boss))["在线"]
        self.assertEqual([("Steve", 130.0, "2分 10秒"), ("Alex", 50.0, "50秒")],
                         [(r["name"], r["score"], r["value"]) for r in board["top"][:2]])
        self.assertEqual(timed["format"], board["display"])
        # editing: the current format is offered first
        again = await self.api(boss, "POST", "/api/leaderboards/combo/check",
                               {"formula": formula, "preview": True, "display": board["display"]})
        self.assertEqual("current", again["preview"]["formats"][0]["field"])
        # back to plain numbers
        await self.api(boss, "PUT", f"/api/leaderboards/combo/{created['id']}",
                       {"label": "在线", "formula": formula, "display": None})
        self.assertEqual("130", (await self.boards(boss))["在线"]["top"][0]["value"])

    async def test_combo_condition_completes_a_task(self) -> None:
        from datetime import datetime
        boss = await self.as_player("boss", elevate=False)
        created = await self.api(boss, "POST", "/api/leaderboards/combo",
                                 {"label": "全服在线", "formula": "[survival:time] + [lobby:time]"})
        await self.boards(boss)
        text = f"combo {created['id']} >= 100"
        task_id = self.jcoin.store.save_task(None, {"tag_id": None, "name": "全网在线", "description": "", "period": "daily",
                                                    "reward": 5, "reward_hidden": 0, "conditions": text, "enabled": 1,
                                                    "sort": 0, "servers": '["survival"]'}, "boss")
        task = self.jcoin.store.task(task_id)
        rules = jcond.parse(text)
        now = datetime.now(self.jcoin.timezone)
        self.assertIsNone(self.jcoin.evaluate(task, rules, "Bob", {}, {}, now, "survival"))     # 5
        done = self.jcoin.evaluate(task, rules, "Steve", {}, {}, now, "survival")               # 130
        self.assertEqual(("Steve", 5), (done["player"], done["reward"]))
        health = self.jcoin.health(task)
        self.assertNotIn("module_MCwebsite", " ".join(i["text"] for i in health["issues"]))

    async def test_performance_history(self) -> None:
        opal = await self.as_player("opal", elevate=False)       # OP on survival only
        steve = await self.as_player("steve")
        self.assertEqual(2, await self.perf.sample())
        widget = await self.api(opal, "GET", "/api/widget/perf")
        self.assertEqual({"survival": True, "lobby": False}, {s["id"]: s["ops"] for s in widget["servers"]})
        # 2.11.0-beta.7: two kinds of value over the same time share a chart, one per y axis
        server_lists = widget["metrics"]["server"]
        self.assertEqual(["tps", "cpu", "world", "players", "storage"], list(server_lists))
        self.assertEqual(({"players"}, {"pingAvg", "pingMax", "linkMs", "proxyPingMs"}, "ms"), (
            set(server_lists["players"]["series"]), set(server_lists["players"]["right"]["series"]),
            server_lists["players"]["right"]["unit"]))
        self.assertEqual(["players", "ping", "cpu", "storage"], list(widget["metrics"]["proxy"]))
        self.assertEqual({"sub:": "Bungee代理-{0}"}, widget["metrics"]["proxy"]["ping"]["named"])
        self.assertNotIn("tps", widget["metrics"]["proxy"])             # 2.11.0-beta.3: a list per kind
        self.assertEqual({"server"}, {s["kind"] for s in widget["servers"]})   # the bot backend: owners only
        data = await self.api(opal, "GET", "/api/perf?server=survival&range=1h")
        [point] = data["points"]
        self.assertEqual(19.5, point["tps"])
        self.assertNotIn("bogus", point)
        self.assertIn("linkMs", point)
        await self.api(opal, "GET", "/api/perf?server=lobby&range=1h", expect=403)
        await self.api(opal, "GET", "/api/perf?server=survival&range=2y", expect=400)
        await self.api(steve, "GET", "/api/widget/perf", expect=404)
        await self.api(steve, "GET", "/api/perf?server=survival&range=1h", expect=403)
        # 2.11.0-beta.3: the bot backend itself, for owners: CPU, memory, links, disk, folder sizes
        boss = await self.as_player("boss")                     # elevated owner
        mine = await self.api(boss, "GET", "/api/widget/perf")
        self.assertEqual(("@backend", "backend", "机器人后台"), tuple(mine["servers"][0][k] for k in ("id", "kind", "name")))
        self.assertIn("files", mine["metrics"]["backend"])
        sampler = self.perf.sampler
        await sampler._task                                    # the folder sizes are walked in a thread
        await self.perf.sample()
        points = (await self.api(boss, "GET", "/api/perf?server=@backend&range=1h"))["points"]
        self.assertEqual(2, len(points))
        self.assertNotIn("diskFreeGb", points[-1])                      # 2.11.0-beta.5: no disk page for the backend
        self.assertNotIn("disk", mine["metrics"]["backend"])
        for key in ("mcLinks", "cores", "cpuProcess", "programMb", "dataMb", "configMb"):
            self.assertIn(key, points[-1])
        self.assertGreater(points[-1]["programMb"], 0)
        await self.api(opal, "GET", "/api/perf?server=@backend&range=1h", expect=403)
        # the route detection (vpnlist): the route in use, its probe targets, how many routes work
        from app.network.probe import RouteResult

        class Monitor:
            probe_targets = {"GitHub": "https://github.com/robots.txt"}
            current = "socks5://127.0.0.1:7890"
            results = [RouteResult(None, None, "超时", (("GitHub", None),)),
                       RouteResult(current, 120.5, "", (("GitHub", 300.0),))]
        self.perf.route_monitor = lambda: Monitor
        sample = sampler.sample(Monitor, 3)
        self.assertEqual((1.0, 2.0, 120.5, 300.0, 3.0),
                         tuple(sample[k] for k in ("routesOk", "routesTotal", "matrixMs", "probe:GitHub", "mcLinks")))
        metrics = (await self.api(boss, "GET", "/api/widget/perf"))["metrics"]["backend"]
        self.assertEqual(({"matrixMs": "Matrix"}, {"probe:": "{0}"}), (metrics["network"]["series"], metrics["network"]["named"]))
        # 2.11.0-beta.4: each world on its own, free disk space, CPU cores
        survival = (await self.api(opal, "GET", "/api/perf?server=survival&range=1h"))["points"][-1]
        self.assertEqual((1.5, 0.25, 40, 50, 1, 0), tuple(survival[k] for k in (
            "world:world", "world:world_nether", "diskFreeGb", "core:0", "pin:0", "mainCore")))
        self.assertEqual("世界-{0} 文件夹", mine["metrics"]["server"]["storage"]["named"]["world:"])
        self.assertNotIn("diskTotalGb", str(mine["metrics"]))
        # old samples are purged
        self.assertEqual(6, self.perf.store.purge(time.time() + 1))   # 2 servers + the backend, twice

    async def test_performance_of_a_proxy(self) -> None:
        """2.11.0-beta.4: proxies are listed (disabled with an old plugin) and sampled; each sub-server's proxy
        ping comes from the proxy's own sample, not the status message; old disk data becomes free space."""
        boss = await self.as_player("boss")
        self.minecraft.proxy = "old"
        tabs = (await self.api(boss, "GET", "/api/widget/perf"))["servers"]
        self.assertEqual([("@backend", "backend", True), ("bungee", "proxy", False)],
                         [(t["id"], t["kind"], t["supported"]) for t in tabs[:2]])
        self.minecraft.proxy = "new"
        self.assertEqual(3, await self.perf.sample())
        survival = (await self.api(boss, "GET", "/api/perf?server=survival&range=1h"))["points"][-1]
        self.assertEqual(7, survival["proxyPingMs"])                       # not the stale 12566
        proxy = (await self.api(boss, "GET", "/api/perf?server=bungee&range=1h"))["points"][-1]
        self.assertEqual((3, 7, 40), (proxy["players"], proxy["sub:surv"], proxy["diskFreeGb"]))
        self.assertNotIn("diskUsedGb", proxy)
        # a sample stored by 2.11.0-beta.3: total and used are shown as the free space
        self.assertEqual({"diskFreeGb": 4.5, "tps": 20}, upgrade({"diskTotalGb": 50.0, "diskUsedGb": 45.5, "tps": 20}))
        self.assertEqual({"diskFreeGb": 9}, upgrade({"diskTotalGb": 50.0, "diskUsedGb": 45.5, "diskFreeGb": 9}))
        at = time.time() - 1800
        self.perf.store.add("bungee", at, {"diskTotalGb": 50.0, "diskUsedGb": 45.5})
        old = [p for p in (await self.api(boss, "GET", "/api/perf?server=bungee&range=1h"))["points"]
               if abs(p["at"] / 1000 - at) < 20]
        self.assertEqual([{"diskFreeGb": 4.5}], [{k: v for k, v in p.items() if k != "at"} for p in old])
        lobby_only = await self.as_player("opal", elevate=False)
        self.assertNotIn("bungee", [t["id"] for t in (await self.api(lobby_only, "GET", "/api/widget/perf"))["servers"]
                                    if t["ops"]])


    async def test_server_addresses_and_proxy_version(self) -> None:
        """2.11.0-beta.7, 服务器概况: the address players connect with, under a proxy or a server not behind one;
        set by the owner or an OP of that server (a proxy: of all its sub-servers with the plugin)."""
        self.minecraft.proxy = "new"           # bungee, with survival behind it; lobby on its own
        opal = await self.as_player("opal", elevate=False)       # OP on survival only
        steve = await self.as_player("steve")
        boss = await self.as_player("boss")
        widget = await self.api(opal, "GET", "/api/widget/server")
        [net] = widget["networks"]
        self.assertEqual(("bungee", "", True), (net["id"], net["address"], net["canEditAddress"]))
        self.assertEqual({"software": "BungeeCord git:BungeeCord-Bootstrap:1.21-R0.4", "minecraft": "1.8.x-1.21.x"},
                         net["version"])
        lobby = next(s for s in widget["servers"] if s["id"] == "lobby")
        self.assertFalse(lobby["canEditAddress"])
        self.assertNotIn("address", next(s for s in widget["servers"] if s["id"] == "survival"))   # behind the proxy
        await self.api(opal, "PUT", "/api/servers/address", {"server": "bungee", "address": " mc.example.com "})
        await self.api(opal, "PUT", "/api/servers/address", {"server": "lobby", "address": "x.cn"}, expect=403)
        await self.api(opal, "PUT", "/api/servers/address", {"server": "survival", "address": "x.cn"}, expect=404)
        await self.api(opal, "PUT", "/api/servers/address", {"server": "bungee", "address": "http://x/"}, expect=400)
        await self.api(steve, "PUT", "/api/servers/address", {"server": "bungee", "address": "x.cn"}, expect=403)
        await self.api(boss, "PUT", "/api/servers/address", {"server": "lobby", "address": "1.2.3.4:25566"})
        seen = await self.api(steve, "GET", "/api/widget/server")       # players see (and copy) them
        self.assertEqual(("mc.example.com", False), (seen["networks"][0]["address"], seen["networks"][0]["canEditAddress"]))
        self.assertEqual("1.2.3.4:25566", next(s for s in seen["servers"] if s["id"] == "lobby")["address"])
        await self.api(boss, "PUT", "/api/servers/address", {"server": "lobby", "address": ""})     # cleared
        self.assertEqual("", next(s for s in (await self.api(steve, "GET", "/api/widget/server"))["servers"]
                                  if s["id"] == "lobby")["address"])
        self.assertEqual(3, self.web.app.store.audit_count(action="servers.address"))


    async def test_task_checked_on_the_website(self) -> None:
        """jcoin 1.7.0 + module_MCwebsite 2.11.0-beta.7: a task ticked for the website is checked when a registered
        player logs in (or opens the site); no game server needed. The 新手礼包: once, 500, %player_name% != tax."""
        boss = await self.as_player("boss")
        created = await self.api(boss, "POST", "/api/ext/jcoin/tasks", {
            "name": "新手礼包", "period": "once", "reward": 500, "conditions": "%player_name% != tax", "enabled": True,
            "servers": ["@website"]})
        task = self.jcoin.store.task(created["id"])
        health = self.jcoin.health(task)
        self.assertEqual(("ok", ["@website"]), (health["state"], health["ready"]), health["issues"])
        before = self.jcoin.store.balance("steve")
        await self.as_player("steve", elevate=False)                    # logging in to the website is enough
        for _ in range(100):
            if self.jcoin.store.balance("steve") != before:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(before + 500, self.jcoin.store.balance("steve"))
        self.assertEqual([], await self.jcoin.on_website_visit("steve"))             # once
        self.assertEqual([], await self.jcoin.on_website_visit("tax"))               # the condition
        view = await self.api(boss, "GET", "/api/ext/jcoin/tasks")           # what players see
        mine = next(t for t in view["tasks"] if t["name"] == "新手礼包")
        self.assertEqual((["网站"], True, True, False), (mine["servers"], mine["website"], mine["common"], mine["done"]))  # boss: logged in before the task existed
        admin = await self.api(boss, "GET", "/api/ext/jcoin/admin")         # the task editor
        self.assertEqual({"id": "@website", "name": "网站（登录 / 打开网页时）", "available": True}, admin["website"])
        self.assertEqual(["@website"], next(t for t in admin["tasks"] if t["name"] == "新手礼包")["servers"])
        # opening the site again within 10 minutes is not a new visit
        calls = []
        self.web.app.website_api.on_visit(calls.append)
        self.web.app.note_visit("alex")
        self.web.app.note_visit("Alex")
        self.assertEqual(["alex"], calls)
        # conditions that need a game server cannot be checked there
        bad = await self.api(boss, "POST", "/api/ext/jcoin/tasks", {
            "name": "有钱", "period": "once", "reward": 1, "conditions": "%vault_eco_balance% >= 10", "enabled": True,
            "servers": ["@website"]})
        health = self.jcoin.health(self.jcoin.store.task(bad["id"]))
        self.assertEqual("paused", health["state"])
        self.assertTrue(any("网站上无法检测" in i["text"] for i in health["issues"]), health["issues"])
        self.assertEqual(["新手礼包"], [d["task"] for d in await self.jcoin.on_website_visit("bob")])   # not 有钱


if __name__ == "__main__":
    unittest.main()
