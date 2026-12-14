"""2.5.0: the profile popup uses its owner's applied CSS (else the visitor's look); the
CSS library's 信息 (version, 检查, download and new versions for the author / OPs);
@mcweb-css as a block browsers skip; 检查 CSS; setting someone else's AuthMe password
without the old one is for elevated owners only."""
# ruff: noqa: I001
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.css.builtin import ADDED, BUILTINS, VARIABLES
from module_mcwebsite.css.check import SiteNames, check_css, parse, version_key
from module_mcwebsite.css.meta import css_meta

import tests.test_240 as previous

S = "/api/ext/social/"
OLD = ("@mcweb-css {\n  名称: 旧主题;\n  css-version: 1.0.0;\n  web: 2.3.0-alpha.1;\n}\n"
       ":root[data-theme] { --bg: #102030; --accnt: red; }\n.crad { color: var(--txt); colr: red; }\n")


def site() -> SiteNames:
    names = SiteNames()
    names.names = {"card", "dialog-body", "app", "social-msg", "social-bubble"}
    names.styled = {"card", "dialog-body"}
    names.variables = {"--slot"}
    return names


class PureTest(unittest.TestCase):
    def test_meta_block_and_the_old_comment(self) -> None:
        self.assertEqual([["名称", "旧主题"], ["css-version", "1.0.0"], ["web", "2.3.0-alpha.1"]], css_meta(OLD))
        self.assertEqual([["名称", "旧"], ["web", "2.2.0"], ["作者", ""]],
                         css_meta("/* @mcweb-css\n 名称: 旧\n web: 2.2.0\n 作者:\n*/\nbody{}"))
        self.assertEqual([["名称", "引号"]], css_meta('@mcweb-css { 名称: "引号"; }'))
        # a block written inside an ordinary comment is not the header
        self.assertEqual([], css_meta("/* @mcweb-css { 名称: x; } is how you write it */ body {}"))
        for key, look in BUILTINS.items():
            meta = dict(css_meta(look["css"]))
            self.assertEqual(look["name"], meta["名称"], key)
            self.assertIn("web", meta)                                # the module version from module.yml

    def test_versions_compare(self) -> None:
        order = ["2.3.0-alpha.1", "2.3.0-beta.2", "2.3.0-rc.1", "2.3.0", "2.4.0-alpha.1", "2.10.0"]
        self.assertEqual(order, sorted(order, key=version_key))
        self.assertEqual((), version_key("没有"))

    def test_check_finds_typos_and_missing_variables(self) -> None:
        result = check_css(OLD, "2.5.0-alpha.1", site())
        self.assertEqual(("2.3.0-alpha.1", True, True), (result["declaredWeb"], result["outdated"], result["themed"]))
        self.assertEqual([("--accnt", 6, "--accent")],
                         [(v["name"], v["line"], v["suggest"]) for v in result["unknownVariables"]])
        self.assertEqual([("--txt", "--text")], [(v["name"], v["suggest"]) for v in result["missingReferences"]])
        self.assertEqual([(".crad", ".card")], [(v["name"], v["suggest"]) for v in result["unknownClasses"]])
        self.assertIn([7, "colr", "red"], result["declarations"])     # for the browser's CSS.supports
        new = {name for names in ADDED.values() for name in names}
        self.assertEqual(new, set(result["newUnset"]))
        self.assertEqual(len(VARIABLES) - 1, len(result["unset"]))   # all but --bg
        self.assertEqual(3, result["issues"])

    def test_check_follows_the_structure(self) -> None:
        css = ('@mcweb-css { web: 2.5.0-alpha.1; }\n'
               '/* .gone { } */ .card::after { content: "{ .nope }"; background: url("a.b{c}.png"); }\n'
               '@media (max-width: 600px) { #app .social-msg { & .social-bubble { color: var(--own, red) } } }\n'
               '@keyframes spin { from { transform: rotate(0) } to { transform: rotate(1turn) } }\n'
               ':root { --own: 1px; } .card { margin: var(--own); padding: var(--slot) }\n')
        result = check_css(css, "2.5.0-alpha.1", site())
        self.assertEqual(0, result["issues"], result)
        self.assertFalse(result["outdated"] or result["themed"])
        self.assertEqual([], result["unset"])                          # no theme: nothing is "missing"
        self.assertEqual(["缺少 1 个 }"], [e["text"] for e in parse(".a { color: red")["errors"]])
        self.assertEqual(["多了一个 }"], [e["text"] for e in parse("}")["errors"]])
        self.assertEqual([], check_css(BUILTINS["auto"]["css"], "2.5.0", site())["unset"])


class SocialFormatsTest(unittest.TestCase):
    def test_template_shows_every_format(self) -> None:
        from module_social.profiles import TEMPLATE
        for sample in ("**", "*斜体*", "__", "~~", "||", "`", "](https://", "data-mx-color=", "data-mx-bg-color=",
                       "<font color=", "<sub>", "<sup>", "- [x]", "- [ ]", "1. ", "> > ", "| :---: |", "```mcfunction",
                       "<details>", "<summary>", "</details>", "\n---\n", "=== 分页：", "{{skin_3D}}"):
            self.assertIn(sample, TEMPLATE)

    def test_team_channel_is_laid_out_like_the_public_one(self) -> None:
        from module_social.web import SocialWeb
        size = {w["id"]: (w["w"], w["h"], w["min_w"], w["min_h"]) for w in SocialWeb.widgets}
        self.assertEqual(size["social_channel"], size["social_team_channel"])


class Website250Test(previous.Website240Test):
    for _name in [n for n in dir(previous.Website240Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def test_profile_popup_uses_the_owners_applied_css(self) -> None:
        alex, steve = await self.as_player("Alex"), await self.as_player("steve")
        await self.api(alex, "PUT", S + "privacy", {"profile_view": "everyone"})
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": ""})
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual("", view["css"])                    # Alex uses the default look: the visitor's own
        await self.api(alex, "PUT", "/api/css/slots/2", {"title": "橙", "css": ":root { --bg: #fff4d6; }"})
        await self.api(alex, "POST", "/api/css/slots/2/enable")
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertIn("--bg: #fff4d6", view["css"])           # the CSS Alex's website uses (the default choice)
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": "", "cssSlot": -1})
        self.assertEqual("", (await self.api(steve, "GET", S + "profile/Alex"))["css"])
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": "", "cssSlot": -2},
                       expect=400)
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": "", "cssSlot": 3})
        self.assertEqual("", (await self.api(steve, "GET", S + "profile/Alex"))["css"])   # empty slot

    async def test_library_info_check_download_and_new_versions(self) -> None:
        alex, steve, boss = await self.as_player("Alex"), await self.as_player("steve"), await self.as_player("boss")
        await self.api(alex, "PUT", "/api/css/slots/1", {"title": "旧", "css": OLD})
        entry = (await self.api(alex, "POST", "/api/css/slots/1/publish", {"name": "旧主题", "category": "dark"}))["id"]
        await self.api(boss, "POST", f"/api/css/library/{entry}/review", {"approve": True})
        info = await self.api(steve, "GET", f"/api/css/library/{entry}/info")
        self.assertEqual((False, False), (info["canEdit"], info["canDownload"]))
        self.assertEqual(("2.3.0-alpha.1", ["--accnt"]),
                         (info["check"]["declaredWeb"], [v["name"] for v in info["check"]["unknownVariables"]]))
        await self.api(steve, "PUT", f"/api/css/library/{entry}/content", {"css": "body{}"}, expect=403)
        mine = await self.api(alex, "GET", f"/api/css/library/{entry}/info")
        self.assertTrue(mine["canDownload"])
        # a new version from a file waits for review; everybody keeps the approved content until then
        await self.api(alex, "PUT", f"/api/css/library/{entry}/content", {"css": "  "}, expect=400)
        result = await self.api(alex, "PUT", f"/api/css/library/{entry}/content",
                                {"css": "@mcweb-css { web: 2.5.0-alpha.1; }\n:root { --bg: #000; }"})
        self.assertFalse(result["approved"])
        mine = await self.api(alex, "GET", f"/api/css/library/{entry}/info")
        self.assertEqual("2.5.0-alpha.1", mine["pendingCheck"]["declaredWeb"])
        self.assertIn("旧主题", (await self.call("GET", f"/api/css/library/{entry}.css", session=steve))[1])
        await self.api(boss, "POST", f"/api/css/library/{entry}/review", {"approve": True})
        self.assertIn("#000", (await self.call("GET", f"/api/css/library/{entry}.css", session=steve))[1])
        # an OP / owner updates at once, from one of their slots
        await self.api(boss, "PUT", "/api/css/slots/3", {"title": "", "css": ":root { --bg: #123456; }"})
        self.assertTrue((await self.api(boss, "PUT", f"/api/css/library/{entry}/content", {"slot": 3}))["approved"])
        self.assertIn("#123456", (await self.call("GET", f"/api/css/library/{entry}.css", session=steve))[1])
        await self.api(boss, "PUT", f"/api/css/library/{entry}/content", {"slot": 2}, expect=400)   # empty
        # 检查 of any text (the slot editor's button)
        checked = await self.api(steve, "POST", "/api/css/check", {"css": ".crad { color: red }"})
        self.assertEqual([".crad"], [c["name"] for c in checked["unknownClasses"]])
        self.assertIn(".card", [c["suggest"] for c in checked["unknownClasses"]])

    async def test_setting_other_passwords_is_for_owners(self) -> None:
        opal, boss = await self.as_player("opal"), await self.as_player("boss")
        me = await self.api(opal, "GET", "/api/me")
        self.assertEqual("op", me["role"])
        self.assertNotIn("admin", [w["id"] for w in me["widgets"]])
        self.assertIn("admin", [w["id"] for w in (await self.api(boss, "GET", "/api/me"))["widgets"]])
        await self.api(opal, "POST", "/api/admin/password", {"player": "steve", "new": "reset1234"}, expect=403)
        await self.api(boss, "POST", "/api/admin/password", {"player": "steve", "new": "reset1234"})
        self.assertEqual("reset1234", self.minecraft.passwords["steve"])
