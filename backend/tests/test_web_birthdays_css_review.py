"""2.0.0-alpha.1: birthdays, the CSS library review, leaderboard names set on
the website, ViaVersion's client range in the server overview."""
# ruff: noqa: I001
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path (before module_mcwebsite)
from module_birthday.days import celebrated_on, days_until
from module_mcwebsite.config.options import WebsiteOptions
from module_mcwebsite.leaderboards.routes import board_label
from module_plugins.catalog import classify

from app.config.settings import load_yaml
from tests.test_web_basics import FakeMinecraft, WebsiteTest

EXAMPLE = Path(__file__).resolve().parents[1] / "modules_src" / "MCwebsite" / "config_MCwebsite.example.yml"


class PureTest(unittest.TestCase):
    def test_example_config(self) -> None:
        raw = load_yaml(EXAMPLE)
        self.assertEqual(13, raw["config_version"])
        options = WebsiteOptions.from_config(raw, Path("/tmp/d"), Path("/tmp"))
        self.assertTrue(options.css_library_review)
        self.assertEqual((True, 60, 30, 300), (options.perf_enabled, options.perf_interval_seconds,
                                               options.perf_keep_days, options.combo_refresh_seconds))
        self.assertTrue(options.birthdays_enabled)
        self.assertEqual(30, options.birthdays_upcoming_days)
        self.assertIn("{player}", options.birthdays_message)

    def test_birthday_dates(self) -> None:
        self.assertEqual(date(2025, 2, 28), celebrated_on(2, 29, 2025))
        self.assertEqual(date(2028, 2, 29), celebrated_on(2, 29, 2028))
        self.assertEqual(0, days_until(12, 7, date(2026, 12, 7)))
        self.assertEqual(1, days_until(12, 8, date(2026, 12, 7)))
        self.assertEqual(364, days_until(12, 6, date(2026, 12, 7)))
        self.assertEqual(0, days_until(2, 29, date(2027, 2, 28)))

    def test_board_label_web_names_win(self) -> None:
        self.assertEqual("杀手榜", board_label("statistic_player_kills", {"statistic_player_kills": "击杀榜"},
                                             {"statistic_player_kills": "杀手榜"}))
        self.assertEqual("击杀榜", board_label("statistic_player_kills", {"statistic_player_kills": "击杀榜"}, {}))

    def test_cross_version_plugins_are_optional(self) -> None:
        for name in ("ajLeaderboards", "ViaVersion", "ViaBackwards", "ViaRewind", "Geyser-Spigot"):
            self.assertEqual("optional", classify({"name": name}, set())[0], name)


class Birthday152Minecraft(FakeMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.integrations = {**self.integrations, "ajLeaderboards": "2.11.0", "ViaVersion": "5.12.3"}

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.birthday":
            self.requests.append((action, data))
            return {"online": True}
        if action == "web.overview":
            result = await super().request(server_id, action, data, timeout)
            return {**result, "crossVersion": {"plugins": {"ViaVersion": "5.12.3", "ViaBackwards": "5.12.3"},
                                               "min": "1.8.x", "max": "1.21.11", "versions": ["1.8.x"]}}
        if action == "web.leaderboards":
            return {"boards": [{"board": "statistic_player_kills", "top": []}], "type": "alltime", "total": 1}
        return await super().request(server_id, action, data, timeout)


class Website152Test(WebsiteTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        from tests.support import module
        self.birthday = module(self.core, "birthday")   # module_birthday since module_MCwebsite 2.12.0-beta.1
        self.minecraft.__class__ = Birthday152Minecraft
        Birthday152Minecraft.__init__(self.minecraft)

    def asked(self, action: str) -> list[dict]:
        return [d for a, d in self.minecraft.requests if a == action]

    async def test_birthday_widget_page_flag_and_greeting(self) -> None:
        today = date.today()
        await self.login("steve", "pw-steve")
        status, widget, _ = await self.call("GET", "/api/widget/birthday")
        self.assertEqual(200, status, widget)
        self.assertIsNone(widget["mine"])
        self.assertEqual(400, (await self.call("PUT", "/api/birthday", {"month": 2, "day": 30}))[0])
        self.assertEqual(400, (await self.call("PUT", "/api/birthday", {"month": "2", "day": 1}))[0])
        status, saved, _ = await self.call("PUT", "/api/birthday", {"month": today.month, "day": today.day, "public": True})
        self.assertEqual(200, status, saved)
        self.assertTrue(saved["today"])
        _, me, _ = await self.call("GET", "/api/me")
        self.assertTrue(me["birthdayToday"])
        _, widget, _ = await self.call("GET", "/api/widget/birthday")
        self.assertTrue(widget["today"])
        self.assertEqual([("Steve", 0)], [(c["name"], c["inDays"]) for c in widget["coming"]])
        # Steve is online (FakeMinecraft overview): greeted once a day on each server
        self.assertEqual(1, await self.birthday.web.greet())
        greeting = self.asked("web.birthday")[0]
        self.assertEqual("Steve", greeting["player"])
        self.assertIn("Steve", greeting["message"])
        self.assertIn("Steve", greeting["announce"])
        self.assertEqual(0, await self.birthday.web.greet())
        # set once: changing or clearing it is up to an OP
        self.assertTrue(widget["locked"])
        self.assertEqual(403, (await self.call("PUT", "/api/birthday", {"month": 1, "day": 1}))[0])
        self.assertEqual(403, (await self.call("DELETE", "/api/birthday"))[0])
        self.assertEqual(403, (await self.call("PUT", "/api/admin/birthdays", {"name": "Steve", "month": 1, "day": 1}))[0])
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)   # an OP
            status, _, _ = await self.call("PUT", "/api/admin/birthdays",
                                           {"name": "Steve", "month": today.month, "day": today.day, "public": False},
                                           session=other)
            self.assertEqual(200, status)
            _, widget, _ = await self.call("GET", "/api/widget/birthday", session=other)
            self.assertEqual([], widget["coming"])                      # private now
            self.assertFalse(widget["locked"])                          # OPs may change their own
            _, admin, _ = await self.call("GET", "/api/widget/birthdays", session=other)
            self.assertEqual(["Steve"], [b["name"] for b in admin["birthdays"]])
            self.assertIn("{player}", admin["example"])
            self.assertEqual(200, (await self.call("DELETE", "/api/admin/birthdays?name=steve", session=other))[0])
        finally:
            await other.close()
        _, me, _ = await self.call("GET", "/api/me")
        self.assertFalse(me["birthdayToday"])
        self.assertEqual(404, (await self.call("GET", "/api/widget/birthdays"))[0])   # players: no admin widget

    async def test_birthday_gifts(self) -> None:
        today = date.today()
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)
            bad = await self.call("POST", "/api/admin/birthday-gifts", {"name": "x", "commands": "wait soon"}, session=other)
            self.assertEqual(400, bad[0])
            self.assertIn("第 1 行", bad[1]["error"])
            status, saved, _ = await self.call("POST", "/api/admin/birthday-gifts", {
                "name": "蛋糕", "servers": ["survival"],
                "commands": "# 礼物\n/give {player} cake 1\nwait 2\ntellraw @a \"{player} @ {server}\"\n"}, session=other)
            self.assertEqual(200, status, saved)
            # unknown servers are dropped → all servers, which (2.1.0) only an elevated owner may choose
            status, error, _ = await self.call("POST", "/api/admin/birthday-gifts",
                                               {"name": "别处", "servers": ["nope"], "commands": "say hi"}, session=other)
            self.assertEqual(403, status, error)
            _, admin, _ = await self.call("GET", "/api/widget/birthdays", session=other)
            self.assertEqual([2], [g["count"] for g in admin["gifts"]])
            status, ran, _ = await self.call("POST", f"/api/admin/birthday-gifts/{saved['id']}/test",
                                             {"player": "Steve", "server": "survival"}, session=other)
            self.assertEqual(200, status, ran)
            sent = self.asked("web.birthday")[-1]
            self.assertEqual("", sent["message"])
            self.assertEqual([{"delay": 0, "command": "give Steve cake 1"}, {"delay": 2.0, "command": 'tellraw @a "Steve @ 生存服"'}],
                             sent["commands"])
        finally:
            await other.close()
        await self.login("steve", "pw-steve")
        await self.call("PUT", "/api/birthday", {"month": today.month, "day": today.day})
        self.assertEqual(1, await self.birthday.web.greet())
        greeting = self.asked("web.birthday")[-1]
        self.assertEqual(["give Steve cake 1", 'tellraw @a "Steve @ 生存服"'], [c["command"] for c in greeting["commands"]])
        self.assertEqual(403, (await self.call("POST", "/api/admin/birthday-gifts", {"commands": "say x"}))[0])

    async def test_share_pin_and_tag_rename(self) -> None:
        import aiohttp
        await self.login("boss", "pw-boss")
        ids = []
        for title in ("一", "二", "三"):
            form = aiohttp.FormData()
            for key, value in (("title", title), ("description", "d"), ("tag", "客户端/电脑")):
                form.add_field(key, value)
            form.add_field("file", b"data-" + title.encode(), filename=f"f{len(ids)}.zip")
            async with self.session.post(self.base + "/api/share/files", data=form,
                                         headers={"X-Requested-With": "mcweb"}) as response:
                ids.append((await response.json())["id"])
        self.assertEqual(200, (await self.call("POST", f"/api/share/files/{ids[0]}/pin", {"pinned": True}))[0])
        _, data, _ = await self.call("GET", "/api/share?sort=time&order=desc")
        self.assertEqual(["一", "三", "二"], [f["title"] for f in data["files"]])
        self.assertTrue(data["files"][0]["pinned"])
        tag = next(t for t in data["tags"] if t["name"] == "客户端")
        _, data, _ = await self.call("GET", f"/api/share?tag={tag['id']}&sort=name&order=desc")
        self.assertEqual("一", data["files"][0]["title"])                    # pinned in any tag and sort
        status, renamed, _ = await self.call("PATCH", f"/api/share/tags/{tag['id']}", {"name": "客户端合集"})
        self.assertEqual(200, status, renamed)
        root = self.web.app.share_root
        self.assertTrue((root / "客户端合集" / "电脑" / "f0.zip").is_file())
        self.assertFalse((root / "客户端").exists())
        _, data, _ = await self.call("GET", "/api/share")
        self.assertEqual({"客户端合集/电脑"}, {f["tagPath"] for f in data["files"]})
        async with self.session.get(self.base + f"/api/share/files/{ids[1]}/download") as response:
            self.assertEqual("data-二".encode(), await response.read())
        sub = next(t for t in data["tags"] if t["name"] == "电脑")
        self.assertEqual(409, (await self.call("PATCH", f"/api/share/tags/{sub['id']}", {"name": "客户端合集"}))[0])
        self.assertEqual(400, (await self.call("PATCH", f"/api/share/tags/{sub['id']}", {"name": "a/b"}))[0])

    async def test_admin_and_audit_widgets(self) -> None:
        await self.login("opal", "pw-opal")
        _, admin, _ = await self.call("GET", "/api/widget/admin")
        self.assertNotIn("entries", admin)
        status, audit, _ = await self.call("GET", "/api/widget/audit")
        self.assertEqual(200, status, audit)
        self.assertIn("entries", audit)

    async def test_birthdays_turned_off(self) -> None:
        self.birthday._options = replace(self.birthday.options, enabled=False)   # config_birthday.yml
        await self.login("steve", "pw-steve")
        self.assertEqual(404, (await self.call("GET", "/api/widget/birthday"))[0])
        self.assertEqual(404, (await self.call("PUT", "/api/birthday", {"month": 1, "day": 1}))[0])

    async def test_css_library_review(self) -> None:
        await self.login("steve", "pw-steve")
        await self.call("PUT", "/api/css/slots/1", {"css": ":root{--bg:#000}", "title": "夜间草稿"})
        status, result, _ = await self.call("POST", "/api/css/slots/1/publish", {"name": "夜间", "category": "dark"})
        self.assertEqual(200, status, result)
        self.assertFalse(result["approved"])
        entry = result["id"]
        _, lib, _ = await self.call("GET", "/api/css/library")
        mine = [e for e in lib["entries"] if not e["builtin"]]
        self.assertFalse(mine[0]["approved"])
        # the author may load it before it is approved
        self.assertEqual(200, (await self.call("POST", "/api/css/slots/2/load", {"from": f"public:{entry}"}))[0])
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)   # an OP
            _, lib, _ = await self.call("GET", "/api/css/library", session=other)
            self.assertEqual(1, lib["pendingReview"])
            self.assertEqual(403, (await self.call("POST", f"/api/css/library/{entry}/review", {"approve": True}))[0])
            self.assertEqual(200, (await self.call("POST", f"/api/css/library/{entry}/review", {"approve": True},
                                                   session=other))[0])
            # the public library cannot be edited directly
            self.assertEqual(400, (await self.call("PATCH", f"/api/css/library/{entry}", {"css": ":root{--bg:#111}"}))[0])
            # the author changes the slot and uploads it as an update: it waits, the approved content stays
            await self.call("PUT", "/api/css/slots/2", {"css": ":root{--bg:#111}", "title": "夜间"})
            _, state, _ = await self.call("GET", "/api/css/slots")
            self.assertEqual("夜间", state["slots"][1]["canUpdateSource"])
            _, edit, _ = await self.call("POST", "/api/css/slots/2/publish", {"update": True, "category": "dark"})
            self.assertFalse(edit["approved"])
            _, text, _ = await self.call("GET", f"/api/css/library/{entry}.css", session=other)
            self.assertEqual(":root{--bg:#000}", text)
            _, text, _ = await self.call("GET", f"/api/css/library/{entry}.css?pending=1", session=other)
            self.assertEqual(":root{--bg:#111}", text)
            await self.call("POST", f"/api/css/library/{entry}/review", {"approve": False}, session=other)
            _, lib, _ = await self.call("GET", "/api/css/library", session=other)
            self.assertFalse([e for e in lib["entries"] if e["id"] == entry][0]["pendingChange"])
            self.assertEqual(0, lib["pendingReview"])
        finally:
            await other.close()
        _, state, _ = await self.call("POST", "/api/css/slots/2/enable")
        self.assertEqual(2, state["active"])
        self.assertEqual(":root{--bg:#111}", (await self.call("GET", "/api/css"))[1])

    async def test_unapproved_css_hidden_from_others(self) -> None:
        await self.login("steve", "pw-steve")
        await self.call("PUT", "/api/css/slots/1", {"css": "a{}"})
        _, result, _ = await self.call("POST", "/api/css/slots/1/publish", {"name": "草稿", "category": "other"})
        third = self.client()
        try:
            self.minecraft.passwords["alex"] = "pw-alex"
            await self.login("alex", "pw-alex", session=third)
            _, lib, _ = await self.call("GET", "/api/css/library", session=third)
            self.assertEqual([], [e for e in lib["entries"] if not e["builtin"]])
            self.assertEqual(404, (await self.call("POST", "/api/css/slots/1/load", {"from": f"public:{result['id']}"},
                                                   session=third))[0])
        finally:
            await third.close()

    async def test_leaderboard_rename_and_cross_version(self) -> None:
        await self.login("steve", "pw-steve")
        self.assertEqual(403, (await self.call("PUT", "/api/leaderboards/names", {"board": "x", "label": "y"}))[0])
        _, widget, _ = await self.call("GET", "/api/widget/server")
        self.assertEqual({"ViaVersion": "5.12.3", "ViaBackwards": "5.12.3"}, widget["servers"][0]["crossVersion"]["plugins"])
        self.assertEqual("1.8.x", widget["servers"][0]["crossVersion"]["min"])
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)
            _, widget, _ = await self.call("GET", "/api/widget/leaderboard", session=other)
            self.assertTrue(widget["renameServers"])   # OP of the server it shows
            status, renamed, _ = await self.call("PUT", "/api/leaderboards/names",
                                                 {"board": "statistic_player_kills", "label": "  人头榜 "}, session=other)
            self.assertEqual(200, status, renamed)
            self.assertEqual("人头榜", renamed["label"])
            _, data, _ = await self.call("GET", "/api/leaderboards?refresh=1", session=other)
            self.assertEqual("人头榜", data["boards"][0]["label"])
            _, renamed, _ = await self.call("PUT", "/api/leaderboards/names",
                                            {"board": "statistic_player_kills", "label": ""}, session=other)
            self.assertEqual("击杀玩家", renamed["label"])
        finally:
            await other.close()


# Only the tests above; the inherited website tests already run in test_web_basics.
for _name in dir(WebsiteTest):
    if _name.startswith("test_") and _name not in Website152Test.__dict__:
        setattr(Website152Test, _name, None)


if __name__ == "__main__":
    unittest.main()
