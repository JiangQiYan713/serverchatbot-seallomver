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
from tests.test_alpha110 import settings


class FakeRequestError(Exception):
    pass


class FakeMinecraft:
    RequestError = FakeRequestError

    def __init__(self) -> None:
        self.integrations = {"AuthMe": "5.6.0", "PlaceholderAPI": "2.11.6", "dynmap": None, "XConomy": "2.26"}
        self.passwords = {"steve": "pw-steve", "opal": "pw-opal", "boss": "pw-boss"}
        self.ops = {"opal", "boss"}
        self.requests: list[tuple[str, dict]] = []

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
                result["placeholders"] = {k: v + "=x" for k, v in data["placeholders"].items()}
            return result
        if action == "web.overview":
            return {"players": [{"name": "Steve", "op": False, "world": "world", "pingMs": 20}],
                    "onlineCount": 1, "maxPlayers": 20, "minecraftVersion": "1.21.1", "tps": 20.0}
        raise FakeRequestError("unknown")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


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
            dynmap_url="https://map.example.org",
        )
        self.web.certs.options = self.web.options.https
        await self.web.start()
        self.base = f"https://127.0.0.1:{self.port}"
        self.session = self.client()

    def client(self) -> aiohttp.ClientSession:
        # The cookie is Secure; an unsafe jar is needed only because the host is an IP.
        return aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=False), cookie_jar=aiohttp.CookieJar(unsafe=True)
        )

    async def asyncTearDown(self) -> None:
        await self.session.close()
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

    async def login(self, name, password, session=None):
        return await self.call("POST", "/api/login", {"name": name, "password": password}, session=session)

    async def test_https_certificate_and_security_headers(self) -> None:
        pem = await asyncio.to_thread(ssl.get_server_certificate, ("127.0.0.1", self.port))
        self.assertIn("BEGIN CERTIFICATE", pem)
        status, page, headers = await self.call("GET", "/")
        self.assertEqual(200, status)
        self.assertIn("<title>我的世界服务器</title>", page)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual("DENY", headers["X-Frame-Options"])
        status, _, _ = await self.call("GET", "/assets/app.js")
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
        self.assertEqual(["server", "account", "skin"], ids)  # no dynmap installed
        for forbidden in ("online", "plugins", "site", "nope"):
            status, _, _ = await self.call("GET", f"/api/widget/{forbidden}")
            self.assertEqual(404, status, forbidden)
        status, account, _ = await self.call("GET", "/api/widget/account")
        self.assertEqual(200, status)
        self.assertEqual("@steve:example.org", account["matrixId"])
        # Configured placeholders plus XConomy's (installed), not Residence's.
        self.assertEqual({"等级", "余额"}, set(account["placeholders"]))

        op = self.client()
        await self.login("opal", "pw-opal", session=op)
        _, me, _ = await self.call("GET", "/api/me", session=op)
        self.assertEqual("op", me["role"])
        self.assertIn("online", [w["id"] for w in me["widgets"]])
        status, online, _ = await self.call("GET", "/api/widget/online", session=op)
        self.assertEqual((200, 1), (status, online["onlineCount"]))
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

    async def test_owner_needs_op(self) -> None:
        self.minecraft.ops.discard("boss")
        await self.login("boss", "pw-boss")
        _, me, _ = await self.call("GET", "/api/me")
        self.assertEqual("player", me["role"])

    async def test_failed_logins_are_rate_limited(self) -> None:
        for _ in range(self.web.options.max_failures_account):
            await self.login("steve", "bad")
        status, error, _ = await self.login("steve", "pw-steve")
        self.assertEqual(429, status)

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
        self.assertEqual(["server"], [w["id"] for w in me["widgets"]])
        self.assertFalse(me["canSync"])
        self.assertEqual(403, (await self.call("PUT", "/api/settings", {"widgets": []}))[0])
        self.assertEqual(403, (await self.call("PUT", "/api/css", "body{}", raw=True))[0])
        self.assertEqual(404, (await self.call("GET", "/api/widget/account"))[0])
        status, server, _ = await self.call("GET", "/api/widget/server")
        self.assertEqual((200, 1), (status, server["onlineCount"]))

    async def test_guest_sessions_are_limited_per_ip(self) -> None:
        from module_mcwebsite import webapp
        for _ in range(webapp.GUEST_SESSIONS_PER_HOUR):
            self.assertEqual(200, (await self.call("POST", "/api/guest"))[0])
        self.assertEqual(429, (await self.call("POST", "/api/guest"))[0])

    async def test_settings_and_css_sync_between_devices(self) -> None:
        await self.login("steve", "pw-steve")
        status, saved, _ = await self.call("PUT", "/api/settings", {
            "theme": "dark",
            "widgets": [{"id": "skin", "enabled": True}, {"id": "account", "enabled": False},
                        {"id": "site", "enabled": True}],  # not visible to a player: dropped
        })
        self.assertEqual(200, status)
        self.assertEqual(["skin", "account", "server"], [w["id"] for w in saved["settings"]["widgets"]])
        css = ":root { --accent: #e67e22; }"
        self.assertEqual(200, (await self.call("PUT", "/api/css", css, raw=True))[0])
        self.assertEqual(400, (await self.call("PUT", "/api/css", "</style><script>", raw=True))[0])
        too_big = "a" * (self.web.options.max_css_bytes + 1)
        self.assertEqual(413, (await self.call("PUT", "/api/css", too_big, raw=True))[0])

        other_device = self.client()
        await self.login("Steve", "pw-steve", session=other_device)
        _, me, _ = await self.call("GET", "/api/me", session=other_device)
        self.assertEqual("dark", me["settings"]["theme"])
        self.assertFalse(me["settings"]["widgets"][1]["enabled"])
        self.assertTrue(me["customCss"]["active"])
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

    async def test_skin_comes_from_plugin_texture(self) -> None:
        from PIL import Image

        buffer = io.BytesIO()
        Image.new("RGBA", (64, 64), (200, 10, 10, 255)).save(buffer, "PNG")
        png = buffer.getvalue()
        original = self.minecraft.request

        async def request(server_id, action, data, timeout=10):
            result = await original(server_id, action, data, timeout)
            if action == "web.player":
                result["skinTexture"] = "https://textures.minecraft.net/texture/" + "ab" * 32
            return result

        self.minecraft.request = request
        fetched = []

        async def download(url):
            fetched.append(url)
            return png

        self.web.app._download_png = download
        await self.login("steve", "pw-steve")
        async with self.session.get(self.base + "/api/skin.png") as response:
            self.assertEqual(200, response.status)
            self.assertEqual(png, await response.read())
        self.assertTrue(fetched[0].startswith("https://textures.minecraft.net/"))


class BundledFilesTest(unittest.TestCase):
    def test_owner_edits_survive_module_updates(self) -> None:
        import logging
        from module_mcwebsite import sync_bundled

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
        from module_mcwebsite.certs import CertManager, HttpsOptions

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
