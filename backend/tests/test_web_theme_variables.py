"""2.4.0: one list of appearance variables (built-in looks, example CSS, style.css /
social.css), built-in looks offered as updates, birthdays a few days ago in 生日管理,
game messages marked apart from website ones, {{skin_3D}} and a profile's own CSS slot."""
# ruff: noqa: I001
import re
import subprocess
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_birthday.days import relative_day
from module_mcwebsite.css.builtin import BUILTINS, REVISION, THEMED, VARIABLES, declarations
from module_social.profile_css import profile_css
from module_social.rich import export_html

import tests.test_web_registration_task_rewards as previous

BACKEND = Path(__file__).resolve().parent.parent
STYLE = BACKEND / "modules_src/MCwebsite/module_mcwebsite/web/assets/style.css"
SOCIAL = BACKEND / "modules_src/social/module_social/web/social.css"
S = "/api/ext/social/"
# variables that belong to one element (set and read by the same rules), not to the look
LOCAL = {"--slot", "--edge", "--gui", "--rows", "--h", "--container", "--cell", "--mask", "--code-rows",
         "--code-digits", "--code-gutter", "--inv-gui"}


class PureTest(unittest.TestCase):
    def test_every_appearance_variable_is_in_the_list(self) -> None:
        names = {name for _, name, *_ in VARIABLES}
        self.assertEqual(len(names), len(VARIABLES))                 # no duplicates
        for path in (STYLE, SOCIAL):
            used = set(re.findall(r"var\((--[a-z0-9-]+)", path.read_text(encoding="utf-8"))) - LOCAL
            self.assertEqual(set(), used - names, path.name)
        result = subprocess.run([sys.executable, "tools/theme_css.py", "--check"], cwd=BACKEND,
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout)        # the stylesheets match the list
        for key, look in BUILTINS.items():
            for name in names:
                self.assertIn(f"{name}:", look["css"], f"{key} {name}")
        self.assertIn("color-mix(in srgb, var(--card) 60%, var(--bg))", declarations(True))

    def test_themed_looks_are_readable(self) -> None:
        def lum(colour: str) -> float:
            parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        def ratio(a: str, b: str) -> float:
            high, low = sorted((lum(a), lum(b)), reverse=True)
            return (high + 0.05) / (low + 0.05)

        names = {name for _, name, *_ in VARIABLES}
        for key, _name, category, _desc, dark, own in THEMED:
            self.assertEqual(set(), set(own) - names, key)              # no typos
            values = {name: (d if dark and d is not None else light) for _, name, light, d, _ in VARIABLES} | own
            self.assertEqual("dark" if dark else "light", category, key)
            text_colour = values["--link"] if dark else values["--accent"]
            for name in ("--text", "--muted", "--danger", "--ok", "--warn"):
                self.assertGreaterEqual(ratio(values[name], values["--card"]), 4.5, f"{key} {name}")
            self.assertGreaterEqual(ratio(text_colour, values["--card"]), 4.5, f"{key} link")
            self.assertGreaterEqual(ratio("#ffffff", values["--accent"]), 4.5, f"{key} button text")
            self.assertIn(f"color-scheme: {'dark' if dark else 'light'};", BUILTINS[key]["css"])

    def test_dark_values_are_safe_under_an_old_light_slot(self) -> None:
        base = {"--bg", "--card", "--text", "--muted", "--border", "--accent"}
        for _, name, _light, dark, _ in VARIABLES:
            if dark is None or name in base or name.startswith("--code-"):
                continue
            hard = re.findall(r"#[0-9a-f]{6}", dark)
            # a fixed dark colour only where it reads on light pages too (accents, not surfaces)
            self.assertFalse(hard and name in {"--input-bg", "--input-border", "--social-other", "--topbar-bg"}, name)

    def test_relative_birthday_days(self) -> None:
        today = date(2026, 12, 13)
        self.assertEqual(-3, relative_day(12, 10, today, 5))
        self.assertEqual(362, relative_day(12, 10, today, 2))     # outside the window: next year's
        self.assertEqual(0, relative_day(12, 13, today, 5))
        self.assertEqual(-1, relative_day(12, 31, date(2027, 1, 1), 5))

    def test_profile_css_is_cleaned(self) -> None:
        css = profile_css('@import url(x.css); a{background:url(https://evil.example/x.png)}'
                          ' b{background:url("/api/ext/social/file/3")} c{background:\\75 rl(http://e)}'
                          ' d{background:image-set("http://e" 1x)} e{color:expression(alert(1))} :root{--bg:#000}')
        self.assertNotIn("evil", css)
        self.assertNotIn("@import", css)
        self.assertNotIn("http://e", css.replace("75 rl(http://e)", ""))   # the escape is broken, not a url
        self.assertIn('url("/api/ext/social/file/3")', css)
        self.assertNotIn("expression(", css)
        self.assertIn(":root{--bg:#000}", css)

    def test_exported_chat_marks_game_messages(self) -> None:
        base = {"deleted": 0, "hidden": 0, "edited": 0, "html": "hi", "plain": "hi", "created": 0,
                "sender_name": "Steve", "server": "lobby", "extra": "{}"}
        page = export_html("t", [{**base, "sender": "steve", "kind": "game"}, {**base, "sender": "alex", "kind": "game"}],
                           "Steve")
        self.assertIn('class="msg mine game"', page)
        self.assertIn('class="msg other game"', page)


class Website240Test(previous.Website230Test):
    for _name in [n for n in dir(previous.Website230Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def test_builtin_looks_offer_their_new_revision(self) -> None:
        steve = await self.as_player("steve")
        await self.api(steve, "POST", "/api/css/slots/2/load", {"from": "builtin:dark"})
        state = await self.api(steve, "GET", "/api/css/slots")
        self.assertIsNone(state["slots"][1]["update"])                     # just loaded: current
        # a slot loaded from the first built-in looks (before revision 2)
        self.web.store.save_css_slot("steve", 2, css=":root[data-theme] { --bg: #111317; }", title="深色",
                                     source="builtin:dark")
        self.web.store.set_css_slot_tracking("steve", 2, source_revision=0)
        state = await self.api(steve, "GET", "/api/css/slots")
        self.assertEqual(REVISION, state["slots"][1]["update"]["revision"])
        state = await self.api(steve, "POST", "/api/css/slots/2/source", {"action": "update"})
        self.assertEqual(BUILTINS["dark"]["css"], state["slots"][1]["css"])
        self.assertIsNone(state["slots"][1]["update"])
        example = (await self.call("GET", "/api/css/example.css", session=steve))[1]
        self.assertNotIn("{{", example.split("*/", 1)[1].replace("{{skin}}", "").replace("{{skin_3D}}", "")
                         .replace("{{inventory}}", ""))
        for _, name, *_ in VARIABLES:
            self.assertIn(f"{name}:", example)

    async def test_birthday_admin_lists_recent_ones_as_past(self) -> None:
        boss = await self.as_player("boss")
        past = date.today() - timedelta(days=2)
        __import__("tests.support", fromlist=["module"]).module(self.core, "birthday").store.set_birthday("Alex", past.month, past.day, True)
        rows = (await self.api(boss, "GET", "/api/widget/birthdays"))["birthdays"]
        self.assertEqual([("Alex", -2)], [(r["name"], r["inDays"]) for r in rows])

    async def test_profile_look_and_3d_skin(self) -> None:
        alex, steve = await self.as_player("Alex"), await self.as_player("steve")
        for player in (alex, steve):
            await self.api(player, "PUT", S + "privacy", {"profile_view": "everyone"})
        self.web.store.save_css_slot("Alex", 3, css=":root { --bg: #102030; } .x { background: url(https://evil.example/a.png) }",
                                     title="蓝")
        settings = self.web.store.settings("Alex")
        self.web.store.save_settings("Alex", {**settings, "viewer": {"background": "#ff8800", "pose": "wave"}})
        mine = await self.api(alex, "GET", "/api/widget/social_profile")
        self.assertEqual([(1, True), (2, True), (3, False)], [(s["slot"], s["empty"]) for s in mine["cssSlots"]])
        self.assertNotIn("{{skin_3D}}", mine["template"])    # social 1.5.0: the popup's side column shows the 3D skin
        await self.api(alex, "PUT", S + "profile", {"markdown": "看 {{skin_3D}}", "gender": "secret", "status": "",
                                                     "cssSlot": 4}, expect=400)
        await self.api(alex, "PUT", S + "profile", {"markdown": "看 {{skin_3D}}", "gender": "secret", "status": "",
                                                     "cssSlot": 3})
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual({"background": "#ff8800", "pose": "wave"}, view["skin3d"])   # the owner's, not the visitor's
        self.assertIn("--bg: #102030", view["css"])
        self.assertNotIn("evil", view["css"])
        # saving without cssSlot (an older page) keeps the choice
        await self.api(alex, "PUT", S + "profile", {"markdown": "没有 3D", "gender": "secret", "status": ""})
        view = await self.api(steve, "GET", S + "profile/Alex")
        # social 1.5.0: the side column's 3D skin (on by default) needs the settings without {{skin_3D}} too
        self.assertEqual(({"background": "#ff8800", "pose": "wave"}, True), (view["skin3d"], "#102030" in view["css"]))
