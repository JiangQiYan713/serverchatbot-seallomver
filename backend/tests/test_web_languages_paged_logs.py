"""2.2.0: website languages, CSS traceability and update notices, paged logs,
followed leaderboards, red packets with tax, chat search / jump, the game format."""
# ruff: noqa: I001
import asyncio
import json
import time
from pathlib import Path
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.css.meta import css_meta

import tests.test_web_roles_owner_social as social_tests


class PureTest(unittest.TestCase):
    def test_css_meta(self) -> None:
        css = "/* @mcweb-css\n   名称: 夜间\n   css-version: 1.2.0\n * web: 2.2.0\n*/\nbody{}"
        self.assertEqual([["名称", "夜间"], ["css-version", "1.2.0"], ["web", "2.2.0"]], css_meta(css))
        self.assertEqual([], css_meta("body { color: red }"))

    def test_language_files(self) -> None:
        from pathlib import Path
        folder = Path(__file__).resolve().parent.parent / "lang"
        for code in ("en", "zh-TW", "ja", "de"):
            data = json.loads((folder / f"{code}.json").read_text(encoding="utf-8"))
            self.assertTrue(data["_meta"]["name"])
            for key, value in data["strings"].items():   # the placeholders survive the translation
                self.assertEqual(sorted(set(__import__("re").findall(r"\{\d+\}", key))),
                                 sorted(set(__import__("re").findall(r"\{\d+\}", value))), f"{code}: {key} → {value}")


class Website220Test(social_tests.Website210Test):
    # the 2.1.0 tests run in test_web_roles_owner_social
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def test_languages_with_fallback_and_override(self) -> None:
        status, data, _ = await self.call("GET", "/api/lang")       # no login needed
        codes = {item["code"]: item["name"] for item in data["languages"]}
        self.assertEqual(("简体中文", "English", "日本語"), (codes["zh-CN"], codes["en"], codes["ja"]))
        _, ja, _ = await self.call("GET", "/api/lang/ja.json")
        self.assertEqual(["ja", "en"], ja["chain"])
        self.assertEqual("ログアウト", ja["strings"]["退出当前账号"])
        lang_dir = Path(__file__).resolve().parents[1] / "lang"
        own_ja = json.loads((lang_dir / "ja.json").read_text(encoding="utf-8"))["strings"]
        en = json.loads((lang_dir / "en.json").read_text(encoding="utf-8"))["strings"]
        only_en = next(key for key in sorted(en) if en[key] and key not in own_ja)
        self.assertEqual(en[only_en], ja["strings"][only_en])       # from en
        override = self.web.app.lang_override_dir
        override.mkdir(parents=True, exist_ok=True)
        (override / "ja.json").write_text(json.dumps({"strings": {"退出当前账号": "さようなら"}}), encoding="utf-8")
        (override / "eo.json").write_text(json.dumps({"_meta": {"name": "Esperanto", "fallback": "en"}, "strings": {}}),
                                          encoding="utf-8")
        _, ja, _ = await self.call("GET", "/api/lang/ja.json")
        self.assertEqual("さようなら", ja["strings"]["退出当前账号"])
        _, data, _ = await self.call("GET", "/api/lang")
        self.assertIn("eo", [item["code"] for item in data["languages"]])
        self.assertEqual(404, (await self.call("GET", "/api/lang/xx.json"))[0])

    async def test_css_traceability_and_update_notices(self) -> None:
        steve, boss = await self.as_player("steve"), await self.as_player("boss")
        header = "/* @mcweb-css\n 名称: 主题\n css-version: 1.0.0\n*/\n"
        await self.api(boss, "PUT", "/api/css/slots/1", {"title": "主题", "css": header + "body{color:red}"})
        published = await self.api(boss, "POST", "/api/css/slots/1/publish", {"name": "主题", "category": "light"})
        library = await self.api(steve, "GET", "/api/css/library")
        entry = next(e for e in library["entries"] if e["id"] == published["id"])
        self.assertEqual([["名称", "主题"], ["css-version", "1.0.0"]], entry["meta"])
        await self.api(steve, "POST", "/api/css/slots/2/load", {"from": f"public:{published['id']}"})
        slots = (await self.api(steve, "GET", "/api/css/slots"))["slots"]
        self.assertIsNone(slots[1]["update"])
        self.assertEqual("1.0.0", dict(slots[1]["meta"])["css-version"])
        # the author publishes a new version (an owner: no review)
        await self.api(boss, "PUT", "/api/css/slots/1", {"title": "主题", "css": header.replace("1.0.0", "1.1.0") + "body{color:blue}"})
        await self.api(boss, "POST", "/api/css/slots/1/publish", {"update": True})
        slots = (await self.api(steve, "GET", "/api/css/slots"))["slots"]
        self.assertEqual("1.1.0", dict(slots[1]["update"]["meta"])["css-version"])
        self.assertIsNone((await self.api(boss, "GET", "/api/css/slots"))["slots"][0]["update"])   # the author's own slot
        skipped = await self.api(steve, "POST", "/api/css/slots/2/source", {"action": "skip"})
        self.assertIsNone(skipped["slots"][1]["update"])
        await self.api(boss, "PUT", "/api/css/slots/1", {"title": "主题", "css": header + "body{color:green}"})
        await self.api(boss, "POST", "/api/css/slots/1/publish", {"update": True})
        self.assertIsNotNone((await self.api(steve, "GET", "/api/css/slots"))["slots"][1]["update"])   # a newer one
        updated = await self.api(steve, "POST", "/api/css/slots/2/source", {"action": "update"})
        self.assertIn("green", updated["slots"][1]["css"])
        self.assertIsNone(updated["slots"][1]["update"])
        muted = await self.api(steve, "POST", "/api/css/slots/2/source", {"action": "mute"})
        self.assertTrue(muted["slots"][1]["noUpdates"])
        async with steve.get(self.base + "/api/css/example.css") as response:
            text = await response.text()
        self.assertIn("@mcweb-css", text)
        self.assertNotIn("{{web_version}}", text)
        self.assertIn(f"web: {self.web.app.version}", text)

    async def test_paged_logs_and_followed_leaderboards(self) -> None:
        boss = await self.as_player("boss")
        for _ in range(3):
            await self.as_player("steve")
        page = await self.api(boss, "GET", "/api/logins?page=2&size=2")
        self.assertEqual((2, 2), (page["page"], len(page["entries"])))
        self.assertGreaterEqual(page["total"], 4)
        widget = await self.api(boss, "GET", "/api/widget/site")
        self.assertEqual(page["total"], widget["loginTotal"])
        audit = await self.api(boss, "GET", "/api/audit?scope=all&page=1&size=1")
        self.assertEqual(1, len(audit["entries"]))
        self.assertGreaterEqual(audit["total"], 1)
        await self.api(boss, "GET", "/api/audit?scope=all&page=x", expect=400)
        # jcoin: ledger and history pages
        for amount in range(12):
            self.jcoin.store.admin_change("Boss", "test", delta=amount + 1)
        coins = await self.api(boss, "GET", "/api/widget/jcoin_coins")
        self.assertEqual((10, 12), (len(coins["ledger"]), coins["ledgerTotal"]))
        second = await self.api(boss, "GET", "/api/ext/jcoin/myledger?page=2&size=10")
        self.assertEqual((2, 12), (len(second["rows"]), second["total"]))
        history = await self.api(boss, "GET", "/api/ext/jcoin/history?page=1&size=5")
        self.assertEqual(0, history["total"])
        # leaderboards: nothing until followed; the order is kept per account
        follow = [{"server": "survival", "board": "b"}, {"server": "survival", "board": "a"}]
        saved = await self.api(boss, "PUT", "/api/leaderboards/follow", {"follow": follow + [follow[0]]})
        self.assertEqual([{"source": "ajlb", **f} for f in follow], saved["follow"])
        steve = await self.as_player("steve")
        await self.api(steve, "PUT", "/api/leaderboards/follow", {"follow": [{"server": "s", "board": "x"}] * 2})
        layout = (await self.api(boss, "GET", "/api/me"))["settings"]["layout"]
        await self.api(boss, "PUT", "/api/settings", {"layout": layout})   # saving the layout keeps them
        self.assertEqual([{"source": "ajlb", **f} for f in follow], self.web.store.settings("boss")["leaderboardFollow"])

    async def test_red_packets_pay_the_transfer_tax(self) -> None:
        S = "/api/ext/social/"
        steve = await self.as_player("steve")
        await self.api(steve, "POST", S + "channel/1/join")
        self.jcoin.store.admin_change("Steve", "test", value=100)
        self.jcoin.store.set_setting("tax_percent", 10)
        sent = await self.api(steve, "POST", S + "channel/1/redpacket", {"count": 4, "total": 45, "mode": "even"})
        self.assertEqual((4, 41), (sent["tax"], sent["sent"]))           # floor(45 × 10 %) = 4
        self.assertEqual(55, self.jcoin.store.balance("Steve"))
        packet = (await self.api(steve, "GET", S + f"redpacket/{sent['packet']}"))["packet"]
        self.assertEqual(41, packet["total"])
        self.jcoin.store.set_setting("tax_percent", 30)
        await self.api(steve, "POST", S + "channel/1/redpacket", {"count": 5, "total": 5, "mode": "even"}, expect=400)

    async def test_chat_search_jump_and_game_format(self) -> None:
        S = "/api/ext/social/"
        steve, alex, boss = await self.as_player("steve"), await self.as_player("alex"), await self.as_player("boss")
        for who in (steve, alex):
            await self.api(who, "POST", S + "channel/1/join")
        ids = []
        for n in range(130):
            ids.append((await self.api(steve if n % 2 else alex, "POST", S + "channel/1/messages", {"html": f"消息 {n} ☀"}))["id"])
        await asyncio.sleep(0.05)
        said = self.minecraft.said[-1][1]
        self.assertEqual(("&8[web]{player_name}: &r{msg}", "Steve"), (said["format"], said["name"]))
        latest = await self.api(alex, "GET", S + "channel/1")
        self.assertEqual((100, True), (len(latest["messages"]), latest["more"]))     # the newest 100 first
        older = await self.api(alex, "GET", S + f"channel/1?before={latest['messages'][0]['id']}")
        self.assertEqual((30, False), (len(older["messages"]), older["more"]))
        found = await self.api(alex, "GET", S + "channel/1/search?sender=steve&q=☀")
        self.assertEqual(65, len(found["messages"]))
        self.assertTrue(all(m["sender"] == "Steve" for m in found["messages"]))
        found = await self.api(alex, "GET", S + "channel/1/search?q=消息 7 ")
        self.assertEqual(ids[7], found["messages"][-1]["id"])
        # deleted messages lose their text for the search; hidden ones only for sender and moderators
        await self.api(steve, "DELETE", S + f"message/{ids[1]}")
        self.assertNotIn(ids[1], [m["id"] for m in (await self.api(alex, "GET", S + "channel/1/search?q=消息 1 ☀"))["messages"]])
        await self.api(boss, "POST", S + f"message/{ids[3]}/hide", {"hidden": True})
        self.assertNotIn(ids[3], [m["id"] for m in (await self.api(alex, "GET", S + "channel/1/search?sender=steve"))["messages"]])
        self.assertIn(ids[3], [m["id"] for m in (await self.api(steve, "GET", S + "channel/1/search?sender=steve"))["messages"]])
        around = await self.api(alex, "GET", S + f"channel/1?around={ids[10]}")
        around_ids = [m["id"] for m in around["messages"]]
        self.assertIn(ids[10], around_ids)
        self.assertEqual((False, True), (around["older"], around["newer"]))
        # a date range
        when = int((time.time() + 3600) * 1000)
        self.assertEqual([], (await self.api(alex, "GET", S + f"channel/1/search?from={when}"))["messages"])
        await self.api(alex, "GET", S + "channel/1/search", expect=400)
