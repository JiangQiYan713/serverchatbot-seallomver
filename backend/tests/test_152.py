"""1.5.0-beta.3: birthdays, the CSS library review, leaderboard names set on
the website, ViaVersion's client range in the server overview."""
# ruff: noqa: I001
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path (before module_mcwebsite)
from module_mcwebsite.birthdays.routes import celebrated_on, days_until
from module_mcwebsite.config.options import WebsiteOptions
from module_mcwebsite.leaderboards.routes import board_label
from module_mcwebsite.plugins.catalog import classify

from app.config.settings import load_yaml
from tests.test_website import FakeMinecraft, WebsiteTest

EXAMPLE = Path(__file__).resolve().parents[1] / "modules_src" / "MCwebsite" / "config_MCwebsite.example.yml"


class PureTest(unittest.TestCase):
    def test_example_config(self) -> None:
        raw = load_yaml(EXAMPLE)
        self.assertEqual(9, raw["config_version"])
        options = WebsiteOptions.from_config(raw, Path("/tmp/d"), Path("/tmp"))
        self.assertTrue(options.css_library_review)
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
        self.assertEqual(1, await self.web.app.greet_birthdays())
        greeting = self.asked("web.birthday")[0]
        self.assertEqual("Steve", greeting["player"])
        self.assertIn("Steve", greeting["message"])
        self.assertIn("Steve", greeting["announce"])
        self.assertEqual(0, await self.web.app.greet_birthdays())
        # a private birthday is not listed for others
        await self.call("PUT", "/api/birthday", {"month": today.month, "day": today.day, "public": False})
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)
            _, widget, _ = await self.call("GET", "/api/widget/birthday", session=other)
            self.assertEqual([], widget["coming"])
        finally:
            await other.close()
        self.assertEqual(200, (await self.call("DELETE", "/api/birthday"))[0])
        _, me, _ = await self.call("GET", "/api/me")
        self.assertFalse(me["birthdayToday"])

    async def test_birthdays_turned_off(self) -> None:
        self.web.app.options = replace(self.web.app.options, birthdays_enabled=False)
        await self.login("steve", "pw-steve")
        self.assertEqual(404, (await self.call("GET", "/api/widget/birthday"))[0])
        self.assertEqual(404, (await self.call("PUT", "/api/birthday", {"month": 1, "day": 1}))[0])

    async def test_css_library_review(self) -> None:
        await self.login("steve", "pw-steve")
        status, result, _ = await self.call("POST", "/api/css/library",
                                            {"name": "夜间", "category": "dark", "css": ":root{--bg:#000}"})
        self.assertEqual(200, status, result)
        self.assertFalse(result["approved"])
        entry = result["id"]
        _, lib, _ = await self.call("GET", "/api/css/library")
        self.assertFalse(lib["entries"][0]["approved"])
        self.assertEqual(200, (await self.call("POST", "/api/css/use", {"choice": f"public:{entry}"}))[0])  # the author may
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)   # an OP
            _, lib, _ = await self.call("GET", "/api/css/library", session=other)
            self.assertEqual(1, lib["pendingReview"])
            self.assertEqual(403, (await self.call("POST", f"/api/css/library/{entry}/review", {"approve": True}))[0])
            self.assertEqual(200, (await self.call("POST", f"/api/css/library/{entry}/review", {"approve": True},
                                                   session=other))[0])
            # the author changes the content: it waits, the approved content stays
            _, edit, _ = await self.call("PATCH", f"/api/css/library/{entry}", {"css": ":root{--bg:#111}"})
            self.assertTrue(edit["waiting"])
            _, text, _ = await self.call("GET", f"/api/css/library/{entry}.css", session=other)
            self.assertEqual(":root{--bg:#000}", text)
            _, text, _ = await self.call("GET", f"/api/css/library/{entry}.css?pending=1", session=other)
            self.assertEqual(":root{--bg:#111}", text)
            await self.call("POST", f"/api/css/library/{entry}/review", {"approve": False}, session=other)
            _, lib, _ = await self.call("GET", "/api/css/library", session=other)
            self.assertFalse(lib["entries"][0]["pendingChange"])
            self.assertEqual(0, lib["pendingReview"])
        finally:
            await other.close()
        _, mine, _ = await self.call("GET", "/api/css/mine")
        self.assertEqual(":root{--bg:#000}", mine["active"])
        self.assertEqual("公共库：夜间", mine["activeName"])

    async def test_unapproved_css_hidden_from_others(self) -> None:
        await self.login("steve", "pw-steve")
        _, result, _ = await self.call("POST", "/api/css/library", {"name": "草稿", "category": "other", "css": "a{}"})
        third = self.client()
        try:
            self.minecraft.passwords["alex"] = "pw-alex"
            await self.login("alex", "pw-alex", session=third)
            _, lib, _ = await self.call("GET", "/api/css/library", session=third)
            self.assertEqual([], lib["entries"])
            self.assertEqual(404, (await self.call("POST", "/api/css/use", {"choice": f"public:{result['id']}"},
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
            self.assertTrue(widget["canRename"])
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


# Only the tests above; the inherited website tests already run in test_website.
for _name in dir(WebsiteTest):
    if _name.startswith("test_") and _name not in Website152Test.__dict__:
        setattr(Website152Test, _name, None)


if __name__ == "__main__":
    unittest.main()
