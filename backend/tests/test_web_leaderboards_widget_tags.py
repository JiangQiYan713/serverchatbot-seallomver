"""2.8.0: feedback lists every module, remembered widget choices, widget tags, web / Parkour
leaderboards with full pages, soft plugin dependencies (hints only for OPs), the unread marker."""
# ruff: noqa: I001
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.widgets.catalog import BY_ID, normalise_prefs
from module_social.store import PUBLIC_CHANNEL

import tests.test_web_roles_owner_social as social_tests

COURSES = {"tower": [("Alex", 61234, 2), ("Steve", 75000, 0), *[(f"P{i}", 80000 + i, 1) for i in range(12)]]}


class PureTest(unittest.TestCase):
    def test_prefs_are_small_and_named(self) -> None:
        self.assertEqual({"map.server": "lobby", "social.unreadMark.dm": False},
                         normalise_prefs({"map.server": "lobby", "social.unreadMark.dm": False, "bad key": 1,
                                          "x": "y" * 300, "obj": {"a": 1}}))
        self.assertEqual(64, len(normalise_prefs({f"k{i}": i for i in range(100)})))

    def test_widget_extras(self) -> None:
        self.assertEqual(("owner",), BY_ID["sessions"].extras)
        self.assertEqual(("op",), BY_ID["leaderboard"].extras)
        self.assertEqual((), BY_ID["account"].extras)


class Leaderboard280Minecraft(social_tests.SocialMinecraft):
    async def request(self, server_id, action, data, timeout=10):
        if action == "web.parkour":
            self.requests.append((action, data))
            rows = [{"position": i + 1, "name": n, "score": t, "pretty": f"{t / 1000:.3f}", "deaths": d}
                    for i, (n, t, d) in enumerate(COURSES["tower"])]
            if data.get("course"):
                offset, limit = data["offset"], data["limit"]
                return {"rows": rows[offset:offset + limit], "hasMore": len(rows) > offset + limit}
            me = next((r for r in rows if r["name"].casefold() == str(data.get("player", "")).casefold()), None)
            return {"boards": [{"board": "tower", "top": rows[:data["top"]], **({"me": me} if me else {})}]}
        if action == "web.leaderboard.page":
            self.requests.append((action, data))
            return {"rows": [{"position": data["offset"] + 1, "name": "Zed", "score": 5, "pretty": "5"}], "hasMore": False}
        return await super().request(server_id, action, data, timeout)


class Website280Test(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = Leaderboard280Minecraft
        self.minecraft.integrations = {**self.minecraft.integrations, "Parkour": "7.2.8", "ajLeaderboards": "2.11.0"}

    async def test_feedback_lists_every_loaded_module(self) -> None:
        steve = await self.as_player("steve")
        self.web.app.loaded_modules = lambda: [{"name": "MCserver", "version": "1.10.0", "state": "running"},
                                                {"name": "MCwebsite", "version": "2.8.0", "state": "running"},
                                                {"name": "jcoin", "version": "1.8.0", "state": "failed"}]
        data = await self.api(steve, "GET", "/api/widget/feedback")
        self.assertEqual(["MCserver", "MCwebsite", "jcoin"], [m["name"] for m in data["modules"] if m["state"] != "disabled"])
        self.assertEqual("failed", data["modules"][2]["state"])
        self.web.app.loaded_modules = None          # an older shell: the two this module knows
        data = await self.api(steve, "GET", "/api/widget/feedback")
        self.assertIn("MCwebsite", [m["name"] for m in data["modules"]])

    async def test_prefs_are_remembered_with_the_account(self) -> None:
        steve = await self.as_player("steve")
        await self.api(steve, "PUT", "/api/prefs", {"key": "map.server", "value": "lobby"})
        await self.api(steve, "PUT", "/api/prefs", {"key": "bad key", "value": 1}, expect=400)
        await self.api(steve, "PUT", "/api/prefs", {"key": "x", "value": {"a": 1}}, expect=400)
        me = await self.api(steve, "GET", "/api/me")
        self.assertEqual({"map.server": "lobby"}, me["settings"]["prefs"])
        await self.api(steve, "PUT", "/api/settings", {"layout": me["settings"]["layout"], "prefs": {}})
        self.assertEqual({"map.server": "lobby"}, (await self.api(steve, "GET", "/api/me"))["settings"]["prefs"])
        await self.api(steve, "PUT", "/api/prefs", {"key": "map.server", "value": None})
        self.assertEqual({}, (await self.api(steve, "GET", "/api/me"))["settings"]["prefs"])
        guest = self.client()
        self.sessions.append(guest)
        await self.call("POST", "/api/guest", session=guest)
        self.assertEqual(403, (await self.call("PUT", "/api/prefs", {"key": "a", "value": 1}, session=guest))[0])

    async def test_widget_tags(self) -> None:
        steve = await self.as_player("steve")
        widgets = {w["id"]: w for w in (await self.api(steve, "GET", "/api/me"))["widgets"]}
        self.assertEqual(["owner"], widgets["sessions"]["extras"])
        self.assertEqual(["op", "owner"], widgets["social_channel"]["extras"])
        self.assertEqual([], widgets["account"]["extras"])

    async def test_web_and_parkour_leaderboards(self) -> None:
        self.jcoin.store.admin_change("Steve", "test", value=50)
        self.jcoin.store.admin_change("Alex", "test", value=80)
        self.jcoin.store.admin_change("Boss", "test", value=999)
        self.jcoin.store.set_setting("operators", ["Boss"])
        steve = await self.as_player("steve")
        widget = await self.api(steve, "GET", "/api/widget/leaderboard")
        self.assertEqual([{"board": "jcoin:jcoin.balance", "label": f"{self.jcoin.coin_name}排行",
                           "description": f"{self.jcoin.coin_name}余额（管理员不参与排名）"}], widget["web"])
        self.assertEqual({("survival", True, True, False), ("lobby", True, True, False)},
                         {(s["id"], s["ajlb"], s["parkour"], s["ops"]) for s in widget["servers"]})
        web = (await self.api(steve, "GET", "/api/leaderboards/web"))["boards"][0]
        self.assertEqual(["Alex", "Steve"], [r["name"] for r in web["top"]])     # the admin is not in the top
        self.assertEqual((2, "50"), (web["me"]["position"], web["me"]["value"]))
        page = await self.api(steve, "GET", "/api/leaderboards/page?source=web&board=jcoin:jcoin.balance&page=0")
        self.assertEqual(["Alex", "Steve", "Boss"], [r["name"] for r in page["rows"]])
        self.assertEqual((-1, "不参与", True), (page["rows"][2]["score"], page["rows"][2]["value"], page["rows"][2]["excluded"]))
        boss = await self.as_player("boss")
        mine = (await self.api(boss, "GET", "/api/leaderboards/web"))["boards"][0]["me"]
        self.assertTrue(mine["excluded"])

        parkour = await self.api(steve, "GET", "/api/leaderboards/parkour?server=survival")
        tower = parkour["boards"][0]
        self.assertEqual(("tower", 10, "Steve", 2), (tower["board"], len(tower["top"]), tower["me"]["name"], tower["me"]["position"]))
        self.assertEqual(0, tower["me"]["deaths"])
        second = await self.api(steve, "GET", "/api/leaderboards/page?source=parkour&server=survival&board=tower&page=1")
        self.assertEqual((4, False, 11), (len(second["rows"]), second["hasMore"], second["rows"][0]["position"]))
        ajlb = await self.api(boss, "GET", "/api/leaderboards/page?source=ajlb&server=survival&board=kills&type=weekly&page=2")
        self.assertEqual({"board": "kills", "type": "weekly", "offset": 20, "limit": 10},
                         [d for a, d in self.minecraft.requests if a == "web.leaderboard.page"][-1])
        self.assertEqual("Zed", ajlb["rows"][0]["name"])
        await self.api(steve, "GET", "/api/leaderboards/page?source=nope&board=x", expect=400)

        follow = [{"source": "web", "server": "x", "board": "jcoin:jcoin.balance"},
                  {"source": "parkour", "server": "survival", "board": "tower"}, {"server": "survival", "board": "kills"}]
        saved = (await self.api(steve, "PUT", "/api/leaderboards/follow", {"follow": follow}))["follow"]
        self.assertEqual([{"source": "web", "server": "", "board": "jcoin:jcoin.balance"},
                          {"source": "parkour", "server": "survival", "board": "tower"},
                          {"source": "ajlb", "server": "survival", "board": "kills"}], saved)
        self.assertEqual(saved, (await self.api(steve, "GET", "/api/widget/leaderboard"))["follow"])

    async def test_old_plugin_without_parkour_requests(self) -> None:
        steve = await self.as_player("steve")
        fake = self.minecraft
        original = fake.request

        async def old(server_id, action, data, timeout=10):
            if action == "web.parkour":
                raise fake.RequestError("未知请求 web.parkour")
            return await original(server_id, action, data, timeout)
        fake.request = old
        data = await self.api(steve, "GET", "/api/leaderboards/parkour?server=survival", expect=409)
        self.assertIn("2.8.0", data["error"])

    async def test_map_without_dynmap_and_hints_only_for_ops(self) -> None:
        self.minecraft.integrations = {k: v for k, v in self.minecraft.integrations.items() if k != "dynmap"}
        steve = await self.as_player("steve")
        self.assertIn("map", [w["id"] for w in (await self.api(steve, "GET", "/api/me"))["widgets"]])
        data = await self.api(steve, "GET", "/api/widget/map")
        self.assertEqual(([], False), (data["servers"], data["opsHints"]))
        opal = await self.as_player("opal", elevate=False)
        self.assertTrue((await self.api(opal, "GET", "/api/widget/map"))["opsHints"])

    async def test_first_load_says_where_the_viewer_had_read(self) -> None:
        steve = await self.as_player("steve")
        channel = (await self.api(steve, "GET", "/api/widget/social_channel"))["channel"]
        if not channel["joined"]:
            await self.api(steve, "POST", f"/api/ext/social/channel/{PUBLIC_CHANNEL}/join")
        store = self.social.store
        first = store.add_message(PUBLIC_CHANNEL, "Alex", "text", "a", "a")
        await self.api(steve, "POST", f"/api/ext/social/channel/{PUBLIC_CHANNEL}/read", {"id": first})
        store.add_message(PUBLIC_CHANNEL, "Alex", "text", "b", "b")
        data = await self.api(steve, "GET", f"/api/ext/social/channel/{PUBLIC_CHANNEL}")
        self.assertEqual(first, data["lastRead"])
        polled = await self.api(steve, "GET", f"/api/ext/social/channel/{PUBLIC_CHANNEL}?since=1")
        self.assertNotIn("lastRead", polled)


if __name__ == "__main__":
    unittest.main()
