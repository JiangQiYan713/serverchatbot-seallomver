"""1.5.0-beta.2: the leaderboard widget (ajLeaderboards), library entries
that already are one of my copies, the leaderboards config section."""
# ruff: noqa: I001
import unittest
from dataclasses import replace
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path (before module_mcwebsite)
from module_mcwebsite.config.options import WebsiteOptions
from module_mcwebsite.leaderboards.routes import board_label
from module_mcwebsite.widgets.catalog import available

from app.config.settings import load_yaml
from tests.test_web_layout_css_library import png
from tests.test_web_basics import FakeMinecraft, WebsiteTest

EXAMPLE = Path(__file__).resolve().parents[1] / "modules_src" / "MCwebsite" / "config_MCwebsite.example.yml"
BOARDS = {
    "boards": [
        {"board": "statistic_player_kills", "top": [
            {"position": 1, "name": "Steve", "uuid": "u1", "score": 12.0, "pretty": "12", "time": ""},
            {"position": 2, "name": "Alex", "uuid": "u2", "score": 3.0, "pretty": "", "time": ""}],
         "me": {"position": 1, "name": "Steve", "score": 12.0, "pretty": "12"}},
        {"board": "statistic_deaths", "top": [], "error": "读取失败：x"},
        {"board": "vault_eco_balance", "top": [{"position": 1, "name": "Opal", "score": 1234.5, "pretty": "1,234.5"}]},
    ],
    "type": "alltime", "plugin": "2.11.0", "total": 3,
}


class OptionsTest(unittest.TestCase):
    def test_example_has_the_leaderboards_section(self) -> None:
        raw = load_yaml(EXAMPLE)
        self.assertGreaterEqual(raw["config_version"], 8)
        options = WebsiteOptions.from_config(raw, Path("/tmp/d"), Path("/tmp"))
        self.assertTrue(options.leaderboards_enabled)
        self.assertEqual(10, options.leaderboards_top)
        bad = {**raw, "leaderboards": {"hidden": "x"}}
        with self.assertRaises(ValueError):
            WebsiteOptions.from_config(bad, Path("/tmp/d"), Path("/tmp"))
        big = WebsiteOptions.from_config({**raw, "leaderboards": {"top": 99, "names": {"a": "甲"}}}, Path("/tmp/d"), Path("/tmp"))
        self.assertEqual(20, big.leaderboards_top)
        self.assertEqual((("a", "甲"),), big.leaderboards_names)

    def test_board_labels(self) -> None:
        self.assertEqual("击杀玩家", board_label("statistic_player_kills", {}))
        self.assertEqual("余额", board_label("vault_eco_balance_fixed", {}))
        self.assertEqual("富豪榜", board_label("vault_eco_balance", {"vault_eco_balance": "富豪榜"}))
        self.assertEqual("some_plugin_value", board_label("some_plugin_value", {}))

    def test_widget_visibility(self) -> None:
        integrations = {"ajLeaderboards": "2.11.0"}
        ids = lambda role, tier: {w.id for w in available(role, integrations, False, leaderboard=tier)}
        self.assertIn("leaderboard", ids("guest", "guest"))
        self.assertNotIn("leaderboard", ids("guest", "player"))
        self.assertIn("leaderboard", ids("player", "player"))
        self.assertNotIn("leaderboard", ids("owner", None))
        # 2.8.0: no ajLeaderboards anywhere no longer hides it (web rankings, Parkour; a note inside)
        self.assertIn("leaderboard", {w.id for w in available("owner", {}, False)})


class Leaderboard151Minecraft(FakeMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.integrations = {**self.integrations, "ajLeaderboards": "2.11.0"}

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.leaderboards":
            self.requests.append((action, data))
            result = {**BOARDS, "type": data["type"]}
            if not data["player"]:
                result = {**result, "boards": [{**b, "me": None} for b in BOARDS["boards"]]}
            return result
        return await super().request(server_id, action, data, timeout)


class Website151Test(WebsiteTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = Leaderboard151Minecraft
        Leaderboard151Minecraft.__init__(self.minecraft)
        self.web.app.store.set_library_state("import", '{"status": "skipped"}')

        async def download(url):
            return png((10, 90, 10, 255))
        self.web.app._download_png = download

    def boards_asked(self) -> list[dict]:
        return [d for a, d in self.minecraft.requests if a == "web.leaderboards"]

    async def test_leaderboards_for_a_player(self) -> None:
        await self.login("steve", "pw-steve")
        status, widget, _ = await self.call("GET", "/api/widget/leaderboard")
        self.assertEqual(200, status, widget)
        self.assertTrue(widget["signedIn"])
        self.assertEqual(["survival"], [s["id"] for s in widget["servers"]])
        status, data, _ = await self.call("GET", "/api/leaderboards?type=weekly")
        self.assertEqual(200, status, data)
        self.assertEqual({"player": "Steve", "type": "weekly", "top": 10}, self.boards_asked()[0])
        kills = data["boards"][0]
        self.assertEqual("击杀玩家", kills["label"])
        self.assertEqual(["12", "3"], [r["value"] for r in kills["top"]])   # a value without "pretty" is formatted
        self.assertEqual(1, kills["me"]["position"])
        self.assertEqual("读取失败：x", data["boards"][1]["error"])
        # cached: the plugin is asked once until refresh=1
        await self.call("GET", "/api/leaderboards?type=weekly")
        self.assertEqual(1, len(self.boards_asked()))
        await self.call("GET", "/api/leaderboards?type=weekly&refresh=1")
        self.assertEqual(2, len(self.boards_asked()))
        self.assertEqual(400, (await self.call("GET", "/api/leaderboards?type=forever"))[0])
        self.assertEqual(404, (await self.call("GET", "/api/leaderboards?server=nope"))[0])

    async def test_hidden_boards_names_and_guests(self) -> None:
        self.web.app.options = replace(self.web.app.options, leaderboards_hidden=("statistic_deaths",),
                                       leaderboards_names=(("vault_eco_balance", "富豪榜"),))
        await self.call("POST", "/api/guest")
        status, data, _ = await self.call("GET", "/api/leaderboards")
        self.assertEqual(200, status, data)
        self.assertEqual(["击杀玩家", "富豪榜"], [b["label"] for b in data["boards"]])
        self.assertIsNone(data["boards"][0]["me"])
        self.assertEqual("", self.boards_asked()[0]["player"])          # guests: no rank asked for
        self.web.app.options = replace(self.web.app.options, leaderboards_guests=False)
        self.assertEqual(404, (await self.call("GET", "/api/leaderboards"))[0])
        self.assertEqual(404, (await self.call("GET", "/api/widget/leaderboard"))[0])

    async def test_turned_off(self) -> None:
        self.web.app.options = replace(self.web.app.options, leaderboards_enabled=False)
        await self.login("boss", "pw-boss")
        self.assertEqual(404, (await self.call("GET", "/api/leaderboards"))[0])
        self.assertEqual(404, (await self.call("GET", "/api/widget/leaderboard"))[0])

    async def test_library_marks_what_i_already_saved(self) -> None:
        await self.login("steve", "pw-steve")
        status, first, _ = await self.call("POST", "/api/skin-library?name=红色骑士&variant=classic",
                                           png((200, 0, 0, 255)), raw=True)
        self.assertEqual(200, status, first)
        _, library, _ = await self.call("GET", "/api/skin-library")
        self.assertIsNone(library["entries"][0]["savedAs"])
        status, saved, _ = await self.call("POST", f"/api/skin-library/{first['id']}/save")
        self.assertEqual(200, status, saved)
        _, library, _ = await self.call("GET", "/api/skin-library")
        self.assertEqual("红色骑士", library["entries"][0]["savedAs"])


# Only the tests above; the inherited website tests already run in test_web_basics.
for _name in dir(WebsiteTest):
    if _name.startswith("test_") and _name not in Website151Test.__dict__:
        setattr(Website151Test, _name, None)


if __name__ == "__main__":
    unittest.main()
