"""module_resourcepack 1.0.0-beta.1: hosting resource packs (owner only), public downloads, the folder tree;
module_MCwebsite 2.11.0-beta.12: uploads streamed to disk, /pub/<name>/…, the external captcha step."""
# ruff: noqa: I001
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from urllib.parse import quote

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import module
from module_resourcepack.packs import PackError, inspect, properties_lines

import tests.test_web_roles_owner_social as social_tests


def pack_zip(meta=None, nested=False, files=None) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        prefix = "MyPack/" if nested else ""
        if meta is not False:
            archive.writestr(prefix + "pack.mcmeta", json.dumps(meta or {"pack": {"pack_format": 46, "description": [{"text": "我的"}, "材质"]}}))
        for name, data in (files or {f"{prefix}assets/minecraft/textures/block/stone.png": b"png"}).items():
            archive.writestr(name, data)
    return out.getvalue()


class PacksTest(unittest.TestCase):
    def check(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.zip"
            path.write_bytes(data)
            return inspect(path)

    def test_inspect(self) -> None:
        data = pack_zip()
        info = self.check(data)
        self.assertEqual((hashlib.sha1(data).hexdigest(), 46, "我的材质", []),  # noqa: S324
                         (info.sha1, info.pack_format, info.description, info.warnings))
        self.assertIn("MyPack/", self.check(pack_zip(nested=True)).warnings[0])
        self.assertIn("没有 pack.mcmeta", self.check(pack_zip(meta=False)).warnings[0])
        with self.assertRaises(PackError):
            self.check(b"not a zip")

    def test_properties(self) -> None:
        self.assertEqual("resource-pack=https\\:\\/\\/mc.example.com\\/pub\\/resourcepack\\/ab.zip\nresource-pack-sha1=ab",
                         properties_lines("https://mc.example.com/pub/resourcepack/ab.zip", "ab"))
        # what Java's Properties.load makes of it again
        value = properties_lines("https://a.b:8443/x=y#z", "s").split("\n")[0].split("=", 1)[1]
        import re
        self.assertEqual("https://a.b:8443/x=y#z", re.sub(r"\\(.)", r"\1", value))


class ResourcePackWebTest(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.rp = module(self.core, "resourcepack")
        await self.rp.start()

    async def asyncTearDown(self) -> None:
        await self.rp.stop()
        await super().asyncTearDown()

    async def upload(self, session, data, name, expect=200, folder=None):
        headers = {"X-Requested-With": "mcweb", "Content-Type": "application/zip", "X-File-Name": quote(name)}
        path = "/api/ext/resourcepack/upload" + (f"?folder={folder}" if folder else "")
        async with session.post(self.base + path, data=data, headers=headers) as response:
            body = json.loads(await response.read())
            self.assertEqual(expect, response.status, body)
            return body

    async def test_hosting(self) -> None:
        boss, steve = await self.as_player("boss"), await self.as_player("steve", elevate=False)
        data = pack_zip()
        await self.upload(steve, data, "x.zip", expect=403)                       # owners only
        await self.api(steve, "GET", "/api/widget/resourcepack_hosting", expect=404)
        pack = (await self.upload(boss, data, "服务器材质 v1.zip"))["pack"]
        sha1 = hashlib.sha1(data).hexdigest()  # noqa: S324
        self.assertEqual((sha1, "服务器材质 v1", 46, f"/pub/resourcepack/{sha1}.zip"),
                         (pack["sha1"], pack["name"], pack["packFormat"], pack["path"]))
        self.assertTrue((self.rp.pack_dir / f"{sha1}.zip").is_file())
        self.assertEqual([], [p.name for p in self.rp.pack_dir.glob(".upload-*")])  # the temporary file is gone
        await self.upload(boss, b"PK nope", "bad.zip", expect=400)
        await self.upload(boss, data, "x.txt", expect=400)
        self.assertEqual([], [p.name for p in self.rp.pack_dir.glob(".upload-*")])
        # the Minecraft client: no login, the same bytes, cacheable
        anonymous = self.client()
        self.sessions.append(anonymous)
        async with anonymous.get(self.base + pack["path"]) as response:
            self.assertEqual((200, data), (response.status, await response.read()))
            self.assertIn("immutable", response.headers["Cache-Control"])
            self.assertEqual("application/zip", response.headers["Content-Type"])
        async with anonymous.get(self.base + "/pub/resourcepack/" + "0" * 40 + ".zip") as response:
            self.assertEqual(404, response.status)
        async with anonymous.get(self.base + "/pub/resourcepack/../resourcepack.db") as response:
            self.assertEqual(404, response.status)
        # folders: a tree; packs move; a folder's contents move up when it is deleted
        top = (await self.api(boss, "POST", "/api/ext/resourcepack/folder", {"name": "生存服"}))["folder"]
        sub = (await self.api(boss, "POST", "/api/ext/resourcepack/folder", {"name": "旧版", "parent": top["id"]}))["folder"]
        await self.api(boss, "PUT", f"/api/ext/resourcepack/folder/{top['id']}", {"parent": sub["id"]}, expect=400)
        await self.api(boss, "PUT", f"/api/ext/resourcepack/pack/{pack['id']}", {"folder": sub["id"], "name": "v1"})
        second = (await self.upload(boss, data, "copy.zip", folder=top["id"]))["pack"]        # same file, stored once
        widget = await self.api(boss, "GET", "/api/widget/resourcepack_hosting")
        self.assertEqual({("v1", sub["id"]), ("copy", top["id"])}, {(p["name"], p["folder"]) for p in widget["packs"]})
        await self.api(boss, "DELETE", f"/api/ext/resourcepack/folder/{sub['id']}")
        widget = await self.api(boss, "GET", "/api/widget/resourcepack_hosting")
        self.assertEqual({top["id"]}, {p["folder"] for p in widget["packs"]})
        await self.api(boss, "DELETE", f"/api/ext/resourcepack/pack/{pack['id']}")
        self.assertTrue((self.rp.pack_dir / f"{sha1}.zip").is_file())                         # still used by "copy"
        await self.api(boss, "DELETE", f"/api/ext/resourcepack/pack/{second['id']}")
        self.assertFalse((self.rp.pack_dir / f"{sha1}.zip").is_file())
        audit = await self.api(boss, "GET", "/api/audit?scope=all&limit=50")
        self.assertIn("resourcepack.upload", {e["action"] for e in audit["entries"]})

    async def test_external_captcha_after_wrong_answers(self) -> None:
        from dataclasses import replace
        from module_mcwebsite.auth import captcha as captcha_module
        app = self.web.app
        app.options = replace(app.options, captcha_after=1, external_captcha="turnstile", external_captcha_site_key="site",
                              external_captcha_secret="secret", external_captcha_after=2)
        status, _, headers = await self.login("steve", "bad")
        self.assertEqual(401, status)
        self.assertNotIn("challenges.cloudflare.com", headers["Content-Security-Policy"].split("frame-src")[0][:60])
        for _ in range(2):
            issued = (await self.call("GET", "/api/captcha"))[1]
            self.assertIn("image", issued)
            status, _, _ = await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                                 "captcha": {"id": issued["id"], "answer": "WRONG"}})
            self.assertEqual(428, status)
        _, issued, headers = await self.call("GET", "/api/captcha")
        self.assertEqual({"provider": "turnstile", "siteKey": "site"}, issued["external"])
        self.assertIn("frame-src https://challenges.cloudflare.com", headers["Content-Security-Policy"])
        seen = []

        async def verify(provider, secret, token, ip):
            seen.append((provider, secret, token))
            return token == "good"
        real = captcha_module.verify_external
        import module_mcwebsite.auth.routes as routes
        routes.verify_external = verify
        try:
            self.assertEqual(428, (await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve"}))[0])
            self.assertEqual(428, (await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                                         "captcha": {"token": "bad"}}))[0])
            status, body, _ = await self.call("POST", "/api/login", {"name": "steve", "password": "pw-steve",
                                                                    "captcha": {"token": "good"}})
            self.assertEqual(200, status, body)
            self.assertEqual([("turnstile", "secret", "bad"), ("turnstile", "secret", "good")], seen)
        finally:
            routes.verify_external = real


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(PacksTest))
    suite.addTests(ResourcePackWebTest(name) for name in vars(ResourcePackWebTest)
                   if name.startswith("test_") and callable(getattr(ResourcePackWebTest, name)))
    return suite
