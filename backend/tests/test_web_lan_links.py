"""其他功能 (module_MCwebsite 2.11.0): owner-set buttons that open LAN panels through the website."""
# ruff: noqa: I001
import unittest

import aiohttp
from aiohttp import web

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.links.routes import lan_address, rewrite_cookie, rewrite_location

import tests.test_web_roles_owner_social as social_tests
from tests.test_web_basics import free_port


class HelpersTest(unittest.TestCase):
    def test_only_lan_addresses(self) -> None:
        for good in ("192.168.1.20", "10.0.0.1", "172.16.5.4", "127.0.0.1", "fd00::5", "[fe80::1]", "169.254.1.1"):
            lan_address(good)
        for bad in ("8.8.8.8", "1.1.1.1", "0.0.0.0", "224.0.0.1", "example.org", "ups.lan", "", "2001:4860::8888"):
            with self.assertRaises(ValueError, msg=bad):
                lan_address(bad)

    def test_redirects_and_cookies_stay_under_the_prefix(self) -> None:
        prefix = "/lan/k/s/"
        origin = "https://192.168.1.20:443"
        self.assertEqual("/lan/k/s/login", rewrite_location(origin + "/login", origin, "/", prefix))
        self.assertEqual("/lan/k/s/status", rewrite_location("/status", origin, "/", prefix))
        self.assertEqual("/lan/k/s/x", rewrite_location("/ups/x", origin, "/ups/", prefix))
        self.assertEqual("next.html", rewrite_location("next.html", origin, "/", prefix))
        self.assertEqual("https://example.org/", rewrite_location("https://example.org/", origin, "/", prefix))
        self.assertEqual("sid=1; HttpOnly; Path=/lan/k/s/",
                         rewrite_cookie("sid=1; Path=/; Domain=192.168.1.20; HttpOnly", prefix))
        self.assertEqual("a=2; Path=/lan/k/s/app", rewrite_cookie("a=2; path=/app", prefix))


class LinksTest(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.seen = []
        panel = web.Application()

        async def page(request):
            self.seen.append((request.method, request.path_qs, dict(request.headers), await request.read()))
            if request.path == "/login":
                response = web.HTTPFound(f"http://127.0.0.1:{self.panel_port}/home")
                response.set_cookie("panel", "1", path="/")
                raise response
            if request.path == "/ws":
                ws = web.WebSocketResponse()
                await ws.prepare(request)
                async for message in ws:
                    await ws.send_str("echo:" + message.data)
                return ws
            return web.Response(text="<html><head><title>UPS</title></head><body>电量 100%</body></html>",
                                content_type="text/html", headers={"X-Frame-Options": "DENY"})
        panel.router.add_route("*", "/{tail:.*}", page)
        self.panel_runner = web.AppRunner(panel)
        await self.panel_runner.setup()
        self.panel_port = free_port()
        await web.TCPSite(self.panel_runner, "127.0.0.1", self.panel_port).start()

    async def asyncTearDown(self) -> None:
        await self.panel_runner.cleanup()
        await super().asyncTearDown()

    def button(self, **extra):
        return {"label": "UPS 面板", "description": "机房", "scheme": "http", "host": "127.0.0.1",
                "port": self.panel_port, "path": "/", "access": "player", "isolate": True, **extra}

    async def test_owner_sets_buttons_players_open_them(self) -> None:
        boss = await self.as_player("boss")                     # elevated owner
        opal = await self.as_player("opal", elevate=False)      # OP
        steve = await self.as_player("steve")                   # player
        await self.api(opal, "POST", "/api/links", self.button(), expect=403)
        await self.api(boss, "POST", "/api/links", self.button(host="8.8.8.8"), expect=400)
        await self.api(boss, "POST", "/api/links", self.button(port=70000), expect=400)
        created = await self.api(boss, "POST", "/api/links", self.button())
        await self.api(boss, "POST", "/api/links", self.button(label="仅 owner", access="owner"))
        mine = await self.api(boss, "GET", "/api/widget/links")
        self.assertTrue(mine["canEdit"])
        self.assertEqual(["UPS 面板", "仅 owner"], [link["label"] for link in mine["links"]])
        self.assertEqual("127.0.0.1", mine["links"][0]["host"])
        theirs = await self.api(steve, "GET", "/api/widget/links")
        self.assertFalse(theirs["canEdit"])
        self.assertEqual(["UPS 面板"], [link["label"] for link in theirs["links"]])
        url = theirs["links"][0]["url"]
        self.assertNotIn("127.0.0.1", str(theirs))           # the LAN address never reaches players
        self.assertNotIn(str(self.panel_port), url)
        # opening it: forwarded, sandboxed, the login cookie of this site is not passed on
        async with steve.get(self.base + url) as response:
            text = await response.text()
            self.assertEqual(200, response.status)
            self.assertIn("电量 100%", text)
            self.assertIn("sandbox", response.headers["Content-Security-Policy"])
            self.assertNotIn("X-Frame-Options", response.headers)
        method, path, headers, _ = self.seen[-1]
        self.assertEqual(("GET", "/"), (method, path))
        self.assertNotIn("mcweb_session", headers.get("Cookie", ""))
        self.assertEqual(f"127.0.0.1:{self.panel_port}", headers["Host"])
        self.assertEqual(1, len(self.web.store.audit_entries(action="links.open")))
        # a redirect to the panel's own address stays under the button; its cookie too
        async with steve.post(self.base + url + "login?x=1", data=b"user=a&pass=b", allow_redirects=False,
                              headers={"Content-Type": "application/x-www-form-urlencoded"}) as response:
            self.assertEqual(302, response.status)
            self.assertEqual(url + "home", response.headers["Location"])
            self.assertIn(f"Path={url}", response.headers["Set-Cookie"])
        self.assertEqual(("POST", "/login?x=1", b"user=a&pass=b"), (self.seen[-1][0], self.seen[-1][1], self.seen[-1][3]))
        # WebSockets are forwarded too
        async with steve.ws_connect(self.base.replace("https", "wss") + url + "ws") as ws:
            await ws.send_str("hi")
            self.assertEqual("echo:hi", (await ws.receive()).data)
        # another session's key or a hidden button: nothing
        owner_url = next(link["url"] for link in mine["links"] if link["label"] == "仅 owner")
        async with steve.get(self.base + owner_url.replace(mine["links"][0]["url"].split("/")[2],
                                                           url.split("/")[2])) as response:
            self.assertEqual(404, response.status)
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as stranger:
            async with stranger.get(self.base + url.replace(url.split("/")[2], "0" * 32)) as response:
                self.assertEqual(403, response.status)
        # not isolated: runs as part of the site, the panel's own headers kept
        await self.api(boss, "PUT", f"/api/links/{created['id']}", self.button(isolate=False))
        async with steve.get(self.base + url) as response:
            self.assertNotIn("sandbox", response.headers.get("Content-Security-Policy", ""))
            self.assertEqual("DENY", response.headers["X-Frame-Options"])
        await self.api(boss, "DELETE", f"/api/links/{created['id']}")
        async with steve.get(self.base + url) as response:
            self.assertEqual(404, response.status)
