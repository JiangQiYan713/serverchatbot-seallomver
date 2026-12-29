"""module_MCwebsite over real HTTPS (self-signed) with a fake Minecraft service."""
import asyncio
import io
import json
import socket
import ssl
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import aiohttp

from tests.support import build_core, module
from tests.test_mcserver_unbound_scope import settings


# module_MCwebsite 2.12.0-beta.1 moved these features into modules; the website tests start them too
SPLIT_MODULES = ("perf", "plugins", "export", "birthday", "LANlink")


async def start_split_modules(core) -> list:
    """Starts the split modules that are loaded (after module_MCwebsite started)."""
    started = []
    for name in SPLIT_MODULES:
        split = next((m.instance for m in core.modules if m.source.name == name), None)
        if split is not None:
            await split.start()
            started.append(split)
    return started

class FakeRequestError(Exception):
    pass


class FakeMinecraft:
    RequestError = FakeRequestError

    def __init__(self) -> None:
        self.integrations = {"AuthMe": "5.6.0", "PlaceholderAPI": "2.11.6", "dynmap": None, "XConomy": "2.26",
                             "SkinsRestorer": "15.12.6", "OpenInv": "5.3.0"}
        self.passwords = {"steve": "pw-steve", "opal": "pw-opal", "boss": "pw-boss"}
        self.ops = {"opal", "boss"}
        self.online = set()
        self.openinv_empty = False
        self.requests: list[tuple[str, dict]] = []
        self.current_skin = {"found": True, "url": "https://textures.minecraft.net/texture/" + "ab" * 32,
                             "variant": "slim"}

    def servers(self):
        return [{
            "serverId": "survival", "displayName": "生存服", "pluginVersion": "1.1.0-alpha.1",
            "platform": "Paper", "features": ["bridge_policy", "module_request"],
            "integrations": self.integrations,
        }]

    def binding_for_player(self, server_id, name):
        return "@steve:example.org" if name.casefold() == "steve" else None

    async def request(self, server_id, action, data, timeout=10):
        self.requests.append((action, data))
        name = str(data.get("player", ""))
        key = name.casefold()
        if action == "web.auth":
            registered = key in self.passwords
            return {"registered": registered, "valid": registered and self.passwords[key] == data["password"]}
        if action == "web.player":
            result = {
                "found": key in self.passwords, "name": name.capitalize(), "uuid": "uuid-" + key,
                "online": False, "op": key in self.ops, "firstPlayed": 1, "lastPlayed": 2,
            }
            if "placeholders" in data:
                if key in self.online:
                    result["placeholders"] = {k: v + "=x" for k, v in data["placeholders"].items()}
                    result["placeholderSource"] = "online"
                elif self.openinv_empty:  # loaded by OpenInv, expansion only knows online players
                    result["placeholders"] = {k: "" for k in data["placeholders"]}
                    result["placeholderSource"] = "openinv"
                else:  # offline, no OpenInv: expansions cannot answer
                    result["placeholders"] = dict(data["placeholders"])
                    result["placeholderSource"] = "offline"
                result["online"] = key in self.online
            return result
        if action == "web.skin.current":
            return dict(self.current_skin)
        if action == "web.skin.apply":
            return {"skin": "mcweb0011", "url": "https://textures.minecraft.net/texture/" + "cd" * 32,
                    "variant": data["variant"], "appliedNow": key in self.online}
        if action == "web.password.change":
            if key not in self.passwords:
                raise FakeRequestError("该游戏名还没有在服务器注册")
            if "oldPassword" in data and data["oldPassword"] != self.passwords[key]:
                return {"changed": False, "reason": "old_password"}
            if data["newPassword"] == "unsafe123":
                return {"changed": False, "reason": "rule", "rule": "PASSWORD_UNSAFE"}
            self.passwords[key] = data["newPassword"]
            return {"changed": True}
        if action == "web.files.list":
            return {"uuid": "uuid-" + key, "world": "world", "files": [
                {"kind": "playerdata", "name": f"uuid-{key}.dat", "path": f"world/playerdata/uuid-{key}.dat",
                 "size": 40000, "modified": 1700000000000},
                {"kind": "stats", "name": f"uuid-{key}.json", "path": f"world/stats/uuid-{key}.json",
                 "size": 12, "modified": 1700000000000}]}
        if action == "web.files.read":
            import base64
            content = (b"N" * 40000) if data["kind"] == "playerdata" else b'{"stats":{}}'
            chunk = content[data["offset"]:data["offset"] + data["length"]]
            return {"size": len(content), "offset": data["offset"], "data": base64.b64encode(chunk).decode(),
                    "eof": data["offset"] + len(chunk) >= len(content)}
        if action == "web.inventory":
            return {"name": name, "available": True, "online": True, "source": "online", "selectedSlot": 0,
                    "inventory": [
                        {"slot": 0, "id": "minecraft:diamond_sword", "count": 1,
                         "enchantments": [{"id": "minecraft:sharpness", "level": 5}], "glint": True},
                        {"slot": 1, "id": "minecraft:stone", "count": 64, "name": "我的石头"},
                        {"slot": 2, "id": "not an id"},
                    ],
                    "enderChest": []}
        if action == "web.overview":
            return {"players": [{"name": "Steve", "op": False, "world": "world", "pingMs": 20}],
                    "onlineCount": 1, "maxPlayers": 20, "minecraftVersion": "1.21.1", "tps": 20.0}
        raise FakeRequestError("unknown")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# The tests before 2.1.0 let OPs manage the website-wide functions; keep that for them.
OLD_MANAGEMENT = {area: "op" for area in ("css", "skins", "share", "birthdays", "feedback", "audit", "jcoin", "social")}


class WebsiteTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.core = build_core(settings(root), root)
        self.minecraft = FakeMinecraft()
        self.core.services["minecraft"] = self.minecraft
        self.web = module(self.core, "MCwebsite")
        self.port = free_port()
        self.web.options = replace(
            self.web.options, host="127.0.0.1", port=self.port, owners=frozenset({"boss"}),
            dynmap_url="https://map.example.org", management=OLD_MANAGEMENT,
            vanilla_textures=False,  # no Mojang downloads in tests
        )
        self.web.certs.options = self.web.options.https
        if hasattr(self, "before_start"):   # (also used by classes that borrow this setup)
            await self.before_start()
        await self.web.start()
        self.split_modules = await start_split_modules(self.core)
        self.base = f"https://127.0.0.1:{self.port}"
        self.session = self.client()

    async def before_start(self) -> None:
        """Hook: runs before module_MCwebsite starts (e.g. to leave data of an older version)."""

    def client(self) -> aiohttp.ClientSession:
        # The cookie is Secure; an unsafe jar is needed only because the host is an IP.
        return aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=False), cookie_jar=aiohttp.CookieJar(unsafe=True)
        )

    async def asyncTearDown(self) -> None:
        await self.session.close()
        for split in reversed(self.split_modules):
            await split.stop()
        await self.web.stop()
        mc = module(self.core, "MCserver")
        mc.database.close()
        self.core.database.close()
        self.directory.cleanup()

    async def call(self, method, path, body=None, *, csrf=True, session=None, raw=False):
        headers = {"X-Requested-With": "mcweb"} if csrf else {}
        kwargs = {"headers": headers}
        if body is not None:
            if raw:
                kwargs["data"] = body
            else:
                kwargs["json"] = body
        async with (session or self.session).request(method, self.base + path, **kwargs) as response:
            text = await response.text()
            try:
                data = json.loads(text)
            except ValueError:
                data = text
            return response.status, data, response.headers

    async def login(self, name, password, session=None, elevate=True):
        """Logs in; an owner ID (2.1.0+) then also elevates with a fresh token
        from the backend, as an owner would with ``owner token get``."""
        result = await self.call("POST", "/api/login", {"name": name, "password": password}, session=session)
        if elevate and result[0] == 200 and name.casefold() in self.web.store.owner_keys():
            token, _ = self.web.store.create_owner_token()
            status, body, _ = await self.call("POST", "/api/owner/elevate", {"token": token}, session=session)
            assert status == 200, body
        return result

    async def test_https_certificate_and_security_headers(self) -> None:
        pem = await asyncio.to_thread(ssl.get_server_certificate, ("127.0.0.1", self.port))
        self.assertIn("BEGIN CERTIFICATE", pem)
        status, page, headers = await self.call("GET", "/")
        self.assertEqual(200, status)
        self.assertIn("<title>我的世界服务器</title>", page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual("DENY", headers["X-Frame-Options"])
        status, _, _ = await self.call("GET", "/assets/js/main.js")
        self.assertEqual(200, status)

    async def test_login_states_roles_and_widget_permissions(self) -> None:
        status, me, _ = await self.call("GET", "/api/me")
        self.assertEqual((200, False, True), (status, me["loggedIn"], me["passwordLogin"]))

        status, error, _ = await self.login("Steve", "wrong")
        self.assertEqual(401, status)
        self.assertIn("密码错误", error["error"])
        status, _, _ = await self.login("nobody", "x")
        self.assertEqual(401, status)

        status, _, headers = await self.login("steve", "pw-steve")
        self.assertEqual(200, status)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("SameSite=Strict", cookie)
        # The password never leaves the auth request.
        self.assertEqual("pw-steve", self.minecraft.requests[-2][1]["password"])
        self.assertNotIn("password", self.minecraft.requests[-1][1])

        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual(("Steve", "player"), (me["name"], me["role"]))
        ids = [w["id"] for w in me["widgets"]]
        # 2.8.0: the map and the leaderboard are there without dynmap / ajLeaderboards (they say so inside)
        # (2.12.0-beta.1: widgets of the split modules come after the built-in ones)
        self.assertCountEqual(["server", "sessions", "account", "skin", "inventory", "export", "security", "css",
                               "feedback", "map", "leaderboard", "birthday", "links"], ids)
        for forbidden in ("online", "plugins", "site", "nope"):
            status, _, _ = await self.call("GET", f"/api/widget/{forbidden}")
            self.assertEqual(404, status, forbidden)
        status, account, _ = await self.call("GET", "/api/widget/account")
        self.assertEqual(200, status)
        self.assertEqual("@steve:example.org", account["servers"][0]["matrixId"])
        # Configured placeholders plus XConomy's (installed), not Residence's.
        self.assertEqual({"等级", "余额"}, set(account["servers"][0]["placeholders"]))
        self.assertIsNone(account["servers"][0]["opSource"])

        # plugin 2.12.0-beta.22: OP through LuckPerms auto-op (not in ops.json while offline) is marked as such
        base_request = self.minecraft.request

        async def autoop(server_id, action, data, timeout=10):
            result = await base_request(server_id, action, data, timeout)
            return {**result, "op": True, "opSource": "luckperms"} if action == "web.player" else result
        self.minecraft.request = autoop
        _, account, _ = await self.call("GET", "/api/widget/account")
        self.assertEqual((True, "luckperms"), (account["servers"][0]["op"], account["servers"][0]["opSource"]))
        self.minecraft.request = base_request

        op = self.client()
        await self.login("opal", "pw-opal", session=op)
        _, me, _ = await self.call("GET", "/api/me", session=op)
        self.assertEqual("op", me["role"])
        self.assertIn("online", [w["id"] for w in me["widgets"]])
        status, online, _ = await self.call("GET", "/api/widget/online", session=op)
        self.assertEqual((200, 1), (status, online["servers"][0]["onlineCount"]))
        self.assertEqual(404, (await self.call("GET", "/api/widget/site", session=op))[0])
        await op.close()

        owner = self.client()
        await self.login("boss", "pw-boss", session=owner)
        _, me, _ = await self.call("GET", "/api/me", session=owner)
        self.assertEqual("owner", me["role"])
        status, site, _ = await self.call("GET", "/api/widget/site", session=owner)
        self.assertEqual(200, status)
        self.assertEqual("self_signed", site["https"]["mode"])
        self.assertTrue(any(not item["ok"] for item in site["recentLogins"]))
        await owner.close()

    async def test_owner_needs_elevation_not_op(self) -> None:
        # 2.1.0: owners are owner IDs that entered a token; OP status does not matter
        self.minecraft.ops.discard("boss")
        await self.login("boss", "pw-boss", elevate=False)
        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual(("player", True), (me["role"], me["ownerId"]))
        token, _ = self.web.store.create_owner_token()
        self.assertEqual(200, (await self.call("POST", "/api/owner/elevate", {"token": token}))[0])
        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual("owner", me["role"])

    async def test_failed_logins_ask_for_a_captcha(self) -> None:
        # 2.11.0-beta.11: failures for the account (or from the IP) only ask for a captcha
        _, me, _ = await self.call("GET", "/api/me")
        self.assertFalse(me["captcha"])
        for _ in range(self.web.app.options.captcha_after):
            self.assertEqual(401, (await self.login("steve", "bad"))[0])
        _, me, _ = await self.call("GET", "/api/me")
        self.assertTrue(me["captcha"])
        status, error, _ = await self.login("steve", "pw-steve")
        self.assertEqual((428, "请输入验证码"), (status, error["error"]))
        from module_mcwebsite.auth import captcha as captcha_module
        drawn = []
        real_draw = captcha_module.draw
        captcha_module.draw = lambda text: drawn.append(text) or real_draw(text)
        try:
            status, issued, _ = await self.call("GET", "/api/captcha")
            self.assertEqual(200, status)
            self.assertTrue(issued["image"].startswith("data:image/png;base64,"))
            wrong = await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                          "captcha": {"id": issued["id"], "answer": "XXXXX"}})
            self.assertEqual(428, wrong[0])
            # used up by the wrong answer
            again = await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                          "captcha": {"id": issued["id"], "answer": drawn[0]}})
            self.assertEqual(428, again[0])
            _, issued, _ = await self.call("GET", "/api/captcha")
            ok = await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                       "captcha": {"id": issued["id"], "answer": drawn[1].lower()}})
            self.assertEqual(200, ok[0], ok[1])
        finally:
            captcha_module.draw = real_draw

    async def test_failed_logins_hard_limit_is_per_account_and_ip(self) -> None:
        self.web.app.options = replace(self.web.app.options, captcha_after=0)
        for _ in range(self.web.app.options.max_failures_account):
            await self.login("steve", "bad")
        self.assertEqual(429, (await self.login("steve", "pw-steve"))[0])
        # another account from the same IP is not locked by steve's count
        self.assertEqual(200, (await self.login("opal", "pw-opal"))[0])

    def test_captchas_are_one_time_and_limited_per_ip(self) -> None:
        from module_mcwebsite.auth.captcha import PER_IP, Captchas
        captchas = Captchas()
        issued = [captchas.issue("1.2.3.4") for _ in range(PER_IP)]
        self.assertTrue(all(issued))
        self.assertIsNone(captchas.issue("1.2.3.4"))
        self.assertIsNotNone(captchas.issue("5.6.7.8"))
        self.assertFalse(captchas.check(issued[0]["id"], "nope"))
        self.assertFalse(captchas.check("unknown", "x"))

    async def test_csrf_header_and_origin_are_required(self) -> None:
        status, _, _ = await self.call("POST", "/api/guest", csrf=False)
        self.assertEqual(403, status)
        async with self.session.post(self.base + "/api/guest", headers={
            "X-Requested-With": "mcweb", "Origin": "https://evil.example"}) as response:
            self.assertEqual(403, response.status)

    async def test_guest_sees_only_guest_widgets_and_cannot_sync(self) -> None:
        status, _, _ = await self.call("POST", "/api/guest")
        self.assertEqual(200, status)
        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual(["server", "sessions", "leaderboard"], [w["id"] for w in me["widgets"]])
        self.assertFalse(me["canSync"])
        self.assertEqual(403, (await self.call("PUT", "/api/settings", {"widgets": []}))[0])
        self.assertEqual(403, (await self.call("PUT", "/api/css/slots/1", {"css": "body{}"}))[0])
        self.assertEqual(404, (await self.call("GET", "/api/widget/account"))[0])
        status, server, _ = await self.call("GET", "/api/widget/server")
        self.assertEqual((200, 1, 1), (status, server["total"], server["servers"][0]["onlineCount"]))

    async def test_guest_sessions_are_limited_per_ip(self) -> None:
        from module_mcwebsite.core import http as webapp
        for _ in range(webapp.GUEST_SESSIONS_PER_HOUR):
            self.assertEqual(200, (await self.call("POST", "/api/guest"))[0])
        self.assertEqual(429, (await self.call("POST", "/api/guest"))[0])

    async def test_settings_and_css_sync_between_devices(self) -> None:
        await self.login("steve", "pw-steve")
        layout = {"tabs": [
            {"id": "home", "name": "首页", "widgets": [
                {"id": "skin", "x": 0, "y": 0, "w": 4, "h": 5},
                {"id": "site", "x": 4, "y": 0, "w": 4, "h": 4}]},  # not visible to a player: dropped
            {"id": "me", "name": "  我的   信息  ", "widgets": [
                {"id": "account", "x": 0, "y": 0, "w": 4, "h": 5},
                {"id": "skin", "x": 5, "y": 0, "w": 4, "h": 5}]}],  # already in 首页: dropped
            "gap": False}
        status, saved, _ = await self.call("PUT", "/api/settings", {"theme": "dark", "layout": layout})
        self.assertEqual(200, status)
        tabs = saved["settings"]["layout"]["tabs"]
        self.assertEqual(["skin"], [w["id"] for w in tabs[0]["widgets"]])
        self.assertEqual("我的 信息", tabs[1]["name"])
        self.assertEqual(["account"], [w["id"] for w in tabs[1]["widgets"]])
        self.assertFalse(saved["settings"]["layout"]["gap"])
        css = ":root { --accent: #e67e22; }"
        self.assertEqual(200, (await self.call("PUT", "/api/css/slots/2", {"css": css}))[0])
        self.assertEqual(200, (await self.call("POST", "/api/css/slots/2/enable"))[0])
        self.assertEqual(400, (await self.call("PUT", "/api/css/slots/1", {"css": "</style><script>"}))[0])
        too_big = "a" * (self.web.options.max_css_bytes + 1)
        self.assertEqual(413, (await self.call("PUT", "/api/css/slots/1", {"css": too_big}))[0])
        self.assertEqual(404, (await self.call("PUT", "/api/css/slots/4", {"css": ""}))[0])

        other_device = self.client()
        await self.login("Steve", "pw-steve", session=other_device)
        _, me, _ = await self.call("GET", "/api/me", session=other_device)
        self.assertEqual("auto", me["settings"]["theme"])   # themes are built-in CSS since 2.0.0-alpha.2
        self.assertEqual(["home", "me"], [t["id"] for t in me["settings"]["layout"]["tabs"]])
        status, body, headers = await self.call("GET", "/api/css", session=other_device)
        self.assertEqual(css, body)
        self.assertTrue(headers["Content-Type"].startswith("text/css"))
        await other_device.close()

    async def test_login_closed_without_required_plugins(self) -> None:
        self.minecraft.integrations = {"AuthMe": None, "PlaceholderAPI": "2.11.6"}
        _, me, _ = await self.call("GET", "/api/me")
        self.assertFalse(me["passwordLogin"])
        self.assertIn("AuthMe", me["loginNotice"])
        self.assertEqual(503, (await self.login("steve", "pw-steve"))[0])

    @staticmethod
    def png(colour=(200, 10, 10, 255), size=(64, 64), extra: bytes = b"") -> bytes:
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGBA", size, colour).save(buffer, "PNG")
        return buffer.getvalue() + extra

    async def upload(self, png, label="", variant="classic"):
        async with self.session.post(
            self.base + f"/api/skins?label={label}&variant={variant}", data=png,
            headers={"X-Requested-With": "mcweb", "Content-Type": "image/png"},
        ) as response:
            return response.status, await response.json()

    async def test_skin_library_starts_with_the_skinsrestorer_skin(self) -> None:
        current = self.png((1, 2, 3, 255))
        fetched = []

        async def download(url):
            fetched.append(url)
            return current

        self.web.app._download_png = download
        await self.login("steve", "pw-steve")
        status, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual(200, status)
        self.assertEqual([("当前皮肤", "slim", True, True)],
                         [(c["label"], c["variant"], c["active"], c["inGame"]) for c in library["copies"]])
        self.assertTrue(fetched[0].startswith("https://textures.minecraft.net/"))
        async with self.session.get(self.base + "/api/skin.png") as response:
            self.assertEqual((200, current), (response.status, await response.read()))
        # Initialised once: a later SkinsRestorer change does not add copies.
        self.minecraft.current_skin = {"found": False}
        self.assertEqual(1, len((await self.call("GET", "/api/skins"))[1]["copies"]))

        self.assertEqual(400, (await self.upload(b"not a png"))[0])
        self.assertEqual(400, (await self.upload(self.png(size=(32, 32))))[0])
        self.assertEqual(413, (await self.upload(b"x" * (64 * 1024)))[0])
        status, created = await self.upload(self.png(extra=b"junk after IEND"), "新皮肤", "slim")
        self.assertEqual(200, status)
        new_id = created["id"]
        _, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual(["当前皮肤", "新皮肤"], [c["label"] for c in library["copies"]])
        async with self.session.get(self.base + f"/api/skins/{new_id}.png") as response:
            stored = await response.read()
        self.assertNotIn(b"junk", stored)  # re-encoded

        status, result, _ = await self.call("POST", f"/api/skins/{new_id}/activate")
        self.assertEqual(200, status)
        action, data = self.minecraft.requests[-1]
        self.assertEqual(("web.skin.apply", "steve", "slim"), (action, data["player"].casefold(), data["variant"]))
        import base64
        self.assertEqual(stored, base64.b64decode(data["png"]))
        _, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual([False, True], [c["active"] for c in library["copies"]])
        old_id = library["copies"][0]["id"]
        self.assertEqual(409, (await self.call("DELETE", f"/api/skins/{new_id}"))[0])
        self.assertEqual(200, (await self.call("PATCH", f"/api/skins/{old_id}", {"label": "  旧的  ", "variant": "classic"}))[0])
        self.assertEqual(400, (await self.call("PATCH", f"/api/skins/{old_id}", {"variant": "huge"}))[0])
        self.assertEqual(200, (await self.call("DELETE", f"/api/skins/{old_id}"))[0])
        _, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual(["新皮肤"], [c["label"] for c in library["copies"]])

        # Another player cannot reach these copies.
        other = self.client()
        await self.login("opal", "pw-opal", session=other)
        self.assertEqual(404, (await self.call("GET", f"/api/skins/{new_id}.png", session=other))[0])
        await other.close()

    async def test_skin_copies_are_limited_and_need_skinsrestorer(self) -> None:
        self.minecraft.current_skin = {"found": False}
        self.web.app.options = replace(self.web.app.options, max_skin_copies=2)
        await self.login("steve", "pw-steve")
        _, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual([], library["copies"])
        self.assertIn("默认皮肤", library["notice"])
        self.assertEqual(200, (await self.upload(self.png()))[0])
        self.assertEqual(200, (await self.upload(self.png()))[0])
        self.assertEqual(409, (await self.upload(self.png()))[0])
        self.minecraft.integrations = {**self.minecraft.integrations, "SkinsRestorer": None}
        _, me, _ = await self.call("GET", "/api/me")
        self.assertNotIn("skin", [w["id"] for w in me["widgets"]])
        self.assertEqual(404, (await self.call("GET", "/api/skins"))[0])
        self.assertEqual(404, (await self.call("GET", "/api/widget/skin"))[0])

    async def test_inventory_permissions_and_names(self) -> None:
        await self.login("steve", "pw-steve")
        status, data, _ = await self.call("GET", "/api/inventory")
        self.assertEqual(200, status)
        self.assertEqual("Steve", self.minecraft.requests[-1][1]["player"])
        # Invalid item ids from the plugin are dropped; names fall back to the id.
        self.assertEqual(["diamond_sword", "我的石头"], [i["label"] for i in data["inventory"]])
        self.assertEqual(["sharpness V"], data["inventory"][0]["enchantmentNames"])
        self.assertEqual(403, (await self.call("GET", "/api/inventory?player=Opal"))[0])
        self.assertEqual(400, (await self.call("GET", "/api/inventory?player=a%20b"))[0])
        await asyncio.sleep(0.1)  # background asset preparation (nothing to download here)
        self.assertEqual(503, (await self.call("GET", "/api/icon?id=minecraft:stone"))[0])  # no set
        self.assertEqual(404, (await self.call("GET", f"/api/icon?id=minecraft:stone&set={data['assets']['key']}"))[0])
        self.assertEqual(400, (await self.call("GET", "/api/icon?id=../x"))[0])

        op = self.client()
        await self.login("opal", "pw-opal", session=op)
        status, data, _ = await self.call("GET", "/api/inventory?player=Steve", session=op)
        self.assertEqual((200, "Steve"), (status, self.minecraft.requests[-1][1]["player"]))
        status, widget, _ = await self.call("GET", "/api/widget/inventories", session=op)
        self.assertEqual((200, [{"name": "Steve", "server": "survival"}]), (status, widget["online"]))
        await op.close()
        status, _, _ = await self.call("GET", "/api/widget/inventories")
        self.assertEqual(404, status)

    async def test_offline_placeholders_come_from_papi_without_stored_values(self) -> None:
        await self.login("steve", "pw-steve")
        self.minecraft.online.add("steve")
        _, account, _ = await self.call("GET", "/api/widget/account")
        self.assertEqual("%player_level%=x", account["servers"][0]["placeholders"]["等级"])
        self.minecraft.online.clear()
        _, account, _ = await self.call("GET", "/api/widget/account")
        # What PAPI answered for the offline player, nothing remembered.
        self.assertEqual("%player_level%", account["servers"][0]["placeholders"]["等级"])
        self.assertNotIn("placeholdersCachedAt", account["servers"][0])
        tables = {row[0] for row in self.web.store._connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertNotIn("player_cache", tables)

    async def test_skin_name_from_the_configured_placeholder(self) -> None:
        original = self.minecraft.request

        async def request(server_id, action, data, timeout=10):
            if action == "web.player" and data.get("placeholders", {}).get("skin"):
                self.assertEqual("%skinsrestorer_skin_name%", data["placeholders"]["skin"])
                return {"found": True, "name": "Steve", "placeholders": {"skin": "Notch"}}
            return await original(server_id, action, data, timeout)

        self.minecraft.request = request

        async def download(url):
            return self.png()

        self.web.app._download_png = download
        await self.login("steve", "pw-steve")
        _, library, _ = await self.call("GET", "/api/skins")
        self.assertEqual(("Notch", "Notch"), (library["skinName"], library["copies"][0]["label"]))

    async def test_viewer_settings_are_cleaned_and_synced(self) -> None:
        await self.login("steve", "pw-steve")
        status, saved, _ = await self.call("PUT", "/api/settings", {
            "widgets": [], "viewer": {"background": "#ABCDEF", "brightness": 999, "lightAzimuth": -5,
                                      "outerLayer": False, "model": "slim", "evil": "<x>"},
        })
        self.assertEqual(200, status)
        viewer = saved["settings"]["viewer"]
        self.assertEqual(("#abcdef", 200, 0, False, "slim"),
                         (viewer["background"], viewer["brightness"], viewer["lightAzimuth"],
                          viewer["outerLayer"], viewer["model"]))
        self.assertNotIn("evil", viewer)
        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual("#abcdef", me["settings"]["viewer"]["background"])


class BundledFilesTest(unittest.TestCase):
    def test_owner_edits_survive_module_updates(self) -> None:
        import logging
        from module_mcwebsite.bundled.sync import sync_bundled

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target = root / "src", root / "dst"
            source.mkdir()
            (source / "a.css").write_text("v1")
            (source / "b.css").write_text("v1")
            logger = logging.getLogger("test")
            sync_bundled(source, target, logger)
            (target / "b.css").write_text("mine")
            (source / "a.css").write_text("v2")
            (source / "b.css").write_text("v2")
            sync_bundled(source, target, logger)
            self.assertEqual("v2", (target / "a.css").read_text())
            self.assertEqual("mine", (target / "b.css").read_text())


class CloudflareOriginTest(unittest.IsolatedAsyncioTestCase):
    async def test_origin_certificate_is_requested_through_route_sessions(self) -> None:
        from datetime import datetime, timedelta, timezone

        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
        from module_mcwebsite.https.certs import CertManager, HttpsOptions

        ca_key = ec.generate_private_key(ec.SECP256R1())
        calls = []

        class Response:
            status = 200

            def __init__(self, body):
                self.body = body

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            @property
            def content(self):
                body = self.body

                class Content:
                    async def iter_chunked(self, size):
                        yield body
                return Content()

        class Session:
            def post(self, url, json, headers):
                calls.append((url, json, headers))
                csr = x509.load_pem_x509_csr(json["csr"].encode())
                now = datetime.now(timezone.utc)
                cert = (
                    x509.CertificateBuilder().subject_name(csr.subject)
                    .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CF Origin")]))
                    .public_key(csr.public_key()).serial_number(1)
                    .not_valid_before(now).not_valid_after(now + timedelta(days=json["requested_validity"]))
                    .sign(ca_key, hashes.SHA256())
                )
                pem = cert.public_bytes(serialization.Encoding.PEM).decode()
                return Response(json_module.dumps({"success": True, "result": {"certificate": pem}}).encode())

        json_module = json

        class Routes:
            def candidates(self):
                return ["socks5://127.0.0.1:7890", None]

            async def request(self, action):
                return await action(Session())

        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            options = HttpsOptions.from_config({
                "mode": "cloudflare_origin", "hostnames": ["mc.example.org"],
                "cloudflare": {"api_token": "cf-token", "validity_days": 365},
            }, data_dir, data_dir)
            manager = CertManager(options, data_dir, Routes())
            context = await manager.ensure()
            self.assertIsInstance(context, ssl.SSLContext)
            url, body, headers = calls[0]
            self.assertEqual("https://api.cloudflare.com/client/v4/certificates", url)
            self.assertEqual(["mc.example.org"], body["hostnames"])
            self.assertEqual("Bearer cf-token", headers["Authorization"])
            self.assertEqual(364, manager.info()["daysLeft"])
            self.assertEqual("socks5://127.0.0.1:7890", manager.route_proxy())
            # Up to date: a second start does not ask Cloudflare again.
            await manager.ensure()
            self.assertEqual(1, len(calls))


if __name__ == "__main__":
    unittest.main()
