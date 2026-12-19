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

import tests.test_web_theme_variables as previous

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
                       "<details>", "<summary>", "</details>", "\n---\n", "=== 分页："):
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

    async def test_team_requests_blacklist_time_limits_and_history(self) -> None:
        steve, alex, carol, boss = (await self.as_player("steve"), await self.as_player("alex"),
                                    await self.as_player("carol"), await self.as_player("boss"))
        store = self.social.store
        self.jcoin.store.admin_change("Steve", "test", value=6000)
        team = (await self.api(steve, "POST", S + "teams", {"name": "红石队"}))["team"]
        tid = team["id"]
        await self.api(steve, "PUT", S + "team/settings", {"approval": "yes"}, expect=400)
        await self.api(steve, "PUT", S + "team/settings", {"approval": True, "notice": "# 欢迎"})
        # outsiders see the notice and members, not the pool; joining asks for approval
        detail = (await self.api(carol, "GET", S + f"team/{tid}"))["team"]
        self.assertEqual(("# 欢迎", ["Steve"], None, None), (detail["notice"], [m["name"] for m in detail["members"]],
                                                            detail["pool"], detail["channel"]))
        result = await self.api(alex, "POST", S + f"team/{tid}/join")
        self.assertTrue(result["requested"])
        self.assertIsNone(result["team"])
        self.assertEqual([(tid, True, False)], [(t["id"], t["requested"], t["joined"]) for t in result["teams"]])
        await self.api(alex, "POST", S + f"team/{tid}/join", expect=409)
        await self.api(alex, "POST", S + "team/request", {"name": "alex", "action": "approve"}, expect=404)  # not in a team
        view = await self.api(steve, "POST", S + "team/request", {"name": "alex", "action": "approve"})
        self.assertEqual(["Steve", "Alex"], [m["name"] for m in view["team"]["members"]])
        home = await self.api(alex, "GET", "/api/widget/social_team")
        self.assertEqual((tid, True), (home["team"]["id"], home["teams"][0]["joined"]))
        self.assertGreater(home["leaveAt"], 0)                                        # can't leave for 2 hours
        await self.api(alex, "POST", S + "team/leave", expect=409)
        # refusing with 拉黑: the join button is off and a hand-made request says why
        await self.api(carol, "POST", S + f"team/{tid}/join")
        await self.api(steve, "POST", S + "team/request", {"name": "carol", "action": "block"})
        self.assertTrue((await self.api(carol, "GET", "/api/widget/social_team"))["teams"][0]["banned"])
        status, error, _ = await self.call("POST", S + f"team/{tid}/join", session=carol)
        self.assertEqual(403, status)
        self.assertIn("拉黑", error["error"])
        # vice leaders manage the blacklist too, but only for ordinary members
        await self.api(alex, "POST", S + "team/blacklist", {"name": "boss"}, expect=403)
        await self.api(steve, "POST", S + "team/role", {"name": "alex", "role": "vice"})
        await self.api(alex, "POST", S + "team/blacklist", {"name": "steve"}, expect=403)
        view = await self.api(alex, "DELETE", S + "team/blacklist", {"name": "carol"})
        self.assertEqual([], view["bans"])
        await self.api(steve, "PUT", S + "team/settings", {"approval": False})
        await self.api(carol, "POST", S + f"team/{tid}/join")
        # time limits: 2 hours before leaving, then 24 hours before any team, 7 days before this one
        await self.api(carol, "POST", S + "team/leave", expect=409)
        with store.db:
            store.db.execute("UPDATE team_members SET joined = joined - 7201 WHERE name_key = 'carol'")
        await self.api(carol, "POST", S + "team/leave")
        status, error, _ = await self.call("POST", S + f"team/{tid}/join", session=carol)
        self.assertEqual(409, status)
        self.assertIn("24 小时", error["error"])
        # creating a team is not limited (the name check comes after the old time check)
        await self.api(carol, "POST", S + "teams", {"name": "x"}, expect=400)
        with store.db:
            store.db.execute("UPDATE team_leaves SET at = at - 25 * 3600")
        status, error, _ = await self.call("POST", S + f"team/{tid}/join", session=carol)
        self.assertEqual(409, status)
        self.assertIn("7 天", error["error"])
        with store.db:
            store.db.execute("UPDATE team_leaves SET at = at - 7 * 86400")
        await self.api(carol, "POST", S + f"team/{tid}/join")
        # blacklisting a member moves them out; being moved out has no waiting time
        view = await self.api(steve, "POST", S + "team/blacklist", {"name": "alex", "note": "刷屏"})
        self.assertEqual((["Steve", "Carol"], ["Alex"]), ([m["name"] for m in view["team"]["members"]],
                                                          [b["name"] for b in view["bans"]]))
        await self.api(steve, "POST", S + "team/remove", {"name": "carol"})
        self.assertIsNone(store.team_of("carol"))
        # the history: leaders / vice leaders of the team and owners (read only); not members, not others
        kinds = [e["kind"] for e in reversed(view["events"])]
        self.assertEqual(["create", "request", "approve", "request", "block", "vice", "unblock", "join", "leave", "join",
                          "remove", "block"], kinds)
        await self.api(alex, "GET", S + f"team/{tid}/members", expect=403)
        owner = await self.api(boss, "GET", S + f"team/{tid}/members")
        self.assertEqual((True, "remove"), (owner["readOnly"], owner["events"][0]["kind"]))
        self.assertIn("social_team_members", [w["id"] for w in (await self.api(steve, "GET", "/api/me"))["widgets"]])
