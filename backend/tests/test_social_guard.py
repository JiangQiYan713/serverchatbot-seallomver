"""module_social 1.9 / module_MCwebsite 2.11.0-beta.11: silent security alerts (script attempts, suspicious
profile links shown to their author only), profile CSS that cannot cover the page, 关系图 plugin tabs."""
# ruff: noqa: I001
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_social.guard import link_problems, link_reason, script_attempt
from module_social.profile_css import profile_css

import tests.test_social_css_check_profiles_teams as previous

S = "/api/ext/social/"
SITE = frozenset({"mc.example.com"})


class GuardTest(unittest.TestCase):
    def test_links(self) -> None:
        bad = ["https://mc.example.com@evil.top/", "https://mc-example.com/login", "https://example.com.evil.top/",
               "https://exarnple.com/", "https://xn--exmple-cua.com/", "http://1.2.3.4/", "https://cdn.x.org/Tool.EXE",
               "https://mc.example.com/api/owner/elevate", "https://x.org/fabric-mod.jar"]
        good = ["https://mc.example.com/", "https://www.example.com/a", "https://mc.example.com/api/ext/social/file/2",
                "https://github.com/a/b", "https://modrinth.com/mod/sodium", "https://www.bilibili.com/video/x"]
        for url in bad:
            self.assertTrue(link_reason(url, SITE), url)
        for url in good:
            self.assertEqual("", link_reason(url, SITE), url)
        # exactly the URL the browser links, also when the link text is a URL too
        markdown = "看 [https://github.com](https://mc-example.com/x) 和 `[a](http://1.2.3.4/)` 以及 https://exarnple.com"
        self.assertEqual({"https://mc-example.com/x", "http://1.2.3.4/"}, set(link_problems(markdown, SITE)))

    def test_script_attempts(self) -> None:
        for text in ["<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<svg/onload=alert(1)>",
                     '<a href="jav&#x09;ascript:alert(1)">x</a>', "<iframe src=//evil>", "[x](javascript:alert(1))"]:
            self.assertTrue(script_attempt(text), text)
        for text in ["<b>粗</b>", '<font color="#ff0000">红</font>', "比分 3:1，one=two", "https://example.com/a?b=c"]:
            self.assertEqual([], script_attempt(text), text)

    def test_profile_css_stays_in_the_popup(self) -> None:
        css = profile_css(".social-profile-panel { contain: none !important; position: fixed; inset: 0 }"
                          " .x { position:-webkit-sticky } .y { position: sticky; }")
        self.assertNotIn("fixed", css)
        self.assertNotIn("sticky", css)
        self.assertNotIn("contain", css)
        self.assertIn("position: absolute", css)


class GuardWebTest(previous.Website250Test):
    async def test_suspicious_links_only_work_for_their_author_and_alert_silently(self) -> None:
        alex, steve, boss = await self.as_player("Alex"), await self.as_player("steve"), await self.as_player("boss")
        await self.api(alex, "PUT", S + "privacy", {"profile_view": "everyone"})
        markdown = "[免费皮肤](https://127.0.0.1@evil.top/login) [正常](https://github.com/x)"
        await self.api(alex, "PUT", S + "profile", {"markdown": markdown, "gender": "secret", "status": ""})
        mine = await self.api(alex, "GET", S + "profile/Alex")
        self.assertNotIn("blockedLinks", mine)                     # the author sees the links as written
        theirs = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual(["https://127.0.0.1@evil.top/login"], theirs["blockedLinks"])
        self.assertEqual(markdown, theirs["markdown"])
        # saving it again does not alert again; Alex sees nothing among their own records
        await self.api(alex, "PUT", S + "profile", {"markdown": markdown, "gender": "secret", "status": "新"})
        alerts = await self.api(boss, "GET", "/api/audit?scope=all&action=security&limit=50")
        self.assertEqual([("security.link", "Alex")], [(e["action"], e["detail"]["player"]) for e in alerts["entries"]])
        self.assertEqual(1, alerts["securityRecent"])
        own = await self.api(alex, "GET", "/api/audit?scope=mine&limit=50")
        self.assertFalse(any(e["action"].startswith("security.") for e in own["entries"]))

    async def test_script_in_a_message_is_sent_harmless_and_alerts(self) -> None:
        steve, boss = await self.as_player("steve"), await self.as_player("boss")
        await self.api(steve, "POST", S + "channel/1/join")
        sent = await self.api(steve, "POST", S + "channel/1/messages", {"html": "你好<img src=x onerror=alert(1)>"})
        self.assertTrue(sent)
        messages = await self.api(steve, "GET", S + "channel/1")
        self.assertEqual("你好", messages["messages"][-1]["html"])
        alerts = await self.api(boss, "GET", "/api/audit?scope=all&action=security.xss&limit=50")
        self.assertEqual(1, len(alerts["entries"]))
        self.assertIn("onerror", alerts["entries"][0]["detail"]["text"])
        await self.api(steve, "POST", S + "channel/1/messages", {"html": "<b>普通</b>"})
        self.assertEqual(1, len((await self.api(boss, "GET", "/api/audit?scope=all&action=security.xss"))["entries"]))

    async def test_plugin_relations_for_ops_only(self) -> None:
        steve, boss = await self.as_player("steve"), await self.as_player("boss")
        data = await self.api(boss, "GET", "/api/feedback/plugins")
        self.assertTrue(data["op"])
        self.assertTrue(all({"id", "name", "kind", "plugins"} <= set(s) for s in data["servers"]))
        # 2.11.0-beta.13: "provides" (plugin.yml, or the well-known ones for older plugins)
        from module_mcwebsite.feedback.routes import KNOWN_PROVIDES
        self.assertEqual(["WorldEdit"], KNOWN_PROVIDES["fastasyncworldedit"])
        self.assertTrue(all("provides" in p for s in data["servers"] for p in s["plugins"]))
        self.minecraft.ops.discard("steve")
        data = await self.api(steve, "GET", "/api/feedback/plugins")
        self.assertEqual([], data["servers"])


def load_tests(loader, tests, pattern):
    """Only the tests written here (GuardWebTest inherits the website test harness and its tests)."""
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(GuardTest))
    suite.addTests(GuardWebTest(name) for name in vars(GuardWebTest) if name.startswith("test_"))
    return suite
