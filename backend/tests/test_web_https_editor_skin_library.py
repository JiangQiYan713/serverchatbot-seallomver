"""1.5.0: HTTPS settings from the website, the skin library stored by the
website (with the import of players' skins and applying copies to chosen
servers), and reading data packages in the browser."""
import gzip
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

import aiohttp
import tests.support  # noqa: F401,I001 - puts the module sources on sys.path
from module_export.inspect import (
    InspectError,
    describe,
    inspect_package,
    read_nbt,
)
from module_mcwebsite.https.certs import HttpsOptions
from module_mcwebsite.https.editor import (
    HttpsEditError,
    plan_update,
    set_value,
    write_config,
)

from app.config.settings import load_yaml
from tests.test_web_layout_css_library import png
from tests.test_web_basics import FakeMinecraft, WebsiteTest

EXAMPLE = Path(__file__).resolve().parents[1] / "modules_src" / "MCwebsite" / "config_MCwebsite.example.yml"


def nbt(payload: bytes) -> bytes:
    """A gzip NBT file: root compound "" with the given child tags."""
    return gzip.compress(b"\x0a\x00\x00" + payload + b"\x00")


def tag(kind: int, name: str, body: bytes) -> bytes:
    raw = name.encode()
    return bytes([kind]) + struct.pack(">H", len(raw)) + raw + body


def nbt_string(text: str) -> bytes:
    raw = text.encode()
    return struct.pack(">H", len(raw)) + raw


PLAYER = nbt(
    tag(6, "Health", struct.pack(">d", 20.0))
    + tag(3, "XpLevel", struct.pack(">i", 30))
    + tag(4, "Big", struct.pack(">q", 2 ** 60))
    + tag(8, "Dimension", nbt_string("minecraft:overworld"))
    + tag(9, "Pos", bytes([6]) + struct.pack(">i", 3) + struct.pack(">ddd", 1.5, 64.0, -3.25))
    + tag(11, "UUID", struct.pack(">i", 4) + struct.pack(">iiii", 1, 2, 3, 4))
    + tag(9, "Inventory", bytes([10]) + struct.pack(">i", 1)
          + tag(8, "id", nbt_string("minecraft:diamond")) + tag(1, "count", b"\x05") + b"\x00")
)


class NbtTest(unittest.TestCase):
    def test_player_file(self) -> None:
        result = read_nbt(PLAYER)
        tree = result["tree"]["v"]
        self.assertEqual({"t": "double", "v": 20.0}, tree["Health"])
        self.assertEqual(30, tree["XpLevel"]["v"])
        self.assertEqual(str(2 ** 60), tree["Big"]["v"])          # beyond JavaScript's safe integers
        self.assertEqual([1.5, 64.0, -3.25], [p["v"] for p in tree["Pos"]["v"]])
        self.assertEqual([1, 2, 3, 4], tree["UUID"]["v"])
        self.assertEqual("minecraft:diamond", tree["Inventory"]["v"][0]["v"]["id"]["v"])
        self.assertFalse(result["truncated"])

    def test_uncompressed_and_broken(self) -> None:
        self.assertIn("Health", read_nbt(gzip.decompress(PLAYER))["tree"]["v"])
        with self.assertRaises(InspectError):
            read_nbt(b"\x08\x00\x00")
        with self.assertRaises(InspectError):
            read_nbt(gzip.decompress(PLAYER)[:20])
        self.assertEqual("error", describe("playerdata/x.dat", b"\x0a\x00")["kind"])

    def test_other_kinds(self) -> None:
        self.assertEqual("json", describe("stats/a.json", b'{"a": [1, 2]}')["kind"])
        self.assertEqual([["a", "b"], ["1", "2"]], describe("t.csv", "a,b\n1,2\n".encode())["rows"])
        self.assertEqual("text", describe("说明.txt", "你好".encode())["kind"])
        self.assertTrue(describe("skin.png", png())["data"].startswith("data:image/png;base64,"))
        self.assertEqual("binary", describe("x.bin", b"\x00\xff\x00")["kind"])


def aes_zip(files: dict[str, bytes], password: str) -> bytes:
    import pyzipper

    buffer = io.BytesIO()
    with pyzipper.AESZipFile(buffer, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as archive:
        archive.setpassword(password.encode())
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class PackageTest(unittest.TestCase):
    def test_reads_an_encrypted_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "p.zip"
            path.write_bytes(aes_zip({"files/生存服/playerdata/u.dat": PLAYER, "MANIFEST.json": b"{}"}, "Secret1"))
            result = inspect_package(path, "Secret1")
            self.assertEqual(["MANIFEST.json", "files/生存服/playerdata/u.dat"], [f["path"] for f in result["files"]])
            self.assertEqual("nbt", result["files"][1]["kind"])
            with self.assertRaises(InspectError):
                inspect_package(path, "wrong")
            path.write_bytes(b"not a zip")
            with self.assertRaises(InspectError):
                inspect_package(path, "x")


class HttpsEditorTest(unittest.TestCase):
    def options(self, **raw):
        with tempfile.TemporaryDirectory() as directory:
            return HttpsOptions.from_config({"mode": "self_signed", "hostnames": ["localhost"], **raw},
                                            Path(directory), Path(directory))

    def test_plan_update_validates(self) -> None:
        current = self.options()
        raw, token = plan_update({"mode": "cloudflare_origin", "hostnames": "mc.example.org\n*.example.org",
                                  "token": "abc_DEF-123", "validityDays": 365}, {"mode": "self_signed"}, current)
        self.assertEqual(["mc.example.org", "*.example.org"], raw["hostnames"])
        self.assertEqual("abc_DEF-123", token)
        self.assertEqual(365, raw["cloudflare"]["validity_days"])
        for bad in ({"mode": "x"}, {"mode": "self_signed", "hostnames": ""},
                    {"mode": "self_signed", "hostnames": "bad host!"},
                    {"mode": "cloudflare_origin", "hostnames": "a.org"},          # no token yet
                    {"mode": "files", "hostnames": "", "certFile": "/etc/passwd"},
                    {"mode": "files", "hostnames": "", "certFile": "../x.pem"},
                    {"mode": "self_signed", "hostnames": "a.org", "validityDays": 12}):
            with self.assertRaises(HttpsEditError, msg=bad):
                plan_update(bad, {}, current)

    def test_rewrites_only_the_https_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config_MCwebsite.yml"
            config.write_text(EXAMPLE.read_text(encoding="utf-8"), encoding="utf-8")
            raw = {"mode": "cloudflare_origin", "hostnames": ["mc.example.org", "1.2.3.4"],
                   "files": {"cert": "certs/a.pem", "key": "certs/a.key"},
                   "cloudflare": {"api_token": "", "api_token_file": "data_MCwebsite/certs/cloudflare-token.txt",
                                  "validity_days": 90},
                   "renew_before_days": 20, "renew": {"use_route_proxy": False}}
            write_config(config, Path(directory) / "backups", raw)
            loaded = load_yaml(config)
            self.assertEqual(raw["hostnames"], loaded["https"]["hostnames"])
            self.assertEqual("cloudflare_origin", loaded["https"]["mode"])
            self.assertEqual(90, loaded["https"]["cloudflare"]["validity_days"])
            self.assertFalse(loaded["https"]["renew"]["use_route_proxy"])
            self.assertEqual("", loaded["https"]["renew"]["command"])   # not touched
            self.assertEqual(load_yaml(EXAMPLE)["site"], loaded["site"])
            text = config.read_text(encoding="utf-8")
            self.assertIn("# 证书来源：", text)                          # comments stay
            self.assertEqual(1, len(list((Path(directory) / "backups").iterdir())))

    def test_set_value_adds_missing_keys(self) -> None:
        text = "a: 1\nhttps:\n  mode: \"files\"\n"
        text = set_value(text, ["https", "renew", "use_route_proxy"], True)
        text = set_value(text, ["https", "hostnames"], ["x.org"])
        self.assertEqual({"a": 1, "https": {"mode": "files", "renew": {"use_route_proxy": True}, "hostnames": ["x.org"]}},
                         json.loads(json.dumps(__import__("yaml").safe_load(text))))


class Library150Minecraft(FakeMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.servers_list = ["survival", "creative"]
        self.stored = {"Steve": "11", "Alex": "22", "Opal": "11"}   # Opal uses the same skin as Steve

    def servers(self):
        base = super().servers()[0]
        return [base, {**base, "serverId": "creative", "displayName": "创造服"}]

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.authme.names":
            self.requests.append((action, data))
            names = sorted(self.stored) + ["Nobody"]
            return {"total": len(names), "names": names[data["offset"]:data["offset"] + data["limit"]], "source": "authme"}
        if action == "web.skin.of":
            self.requests.append((action, data))
            skins = []
            for name in data["names"]:
                if name in self.stored:
                    digest = self.stored[name] * 32
                    skins.append({"name": name, "found": True, "skin": f"{name.lower()}-skin", "variant": "classic",
                                  "url": "https://textures.minecraft.net/texture/" + digest,
                                  "value": "v-" + digest[:4], "signature": "s-" + digest[:4]})
                else:
                    skins.append({"name": name, "found": False})
            return {"skins": skins}
        if action == "web.skin.apply":
            self.requests.append((action, {**data, "server": server_id}))
            return {"url": "https://textures.minecraft.net/texture/" + "cd" * 32, "appliedNow": False,
                    "value": data.get("value") or "signed-value", "signature": data.get("signature") or "signed-sig"}
        return await super().request(server_id, action, data, timeout)


class Website150Test(WebsiteTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = Library150Minecraft
        Library150Minecraft.__init__(self.minecraft)
        colours = {}

        async def download(url):
            return colours.setdefault(url, png((len(colours) * 50 % 255, 90, 10, 255)))
        self.web.app._download_png = download
        # The automatic first import (started with the site) is tested by hand below.
        self.web.app.store.set_library_state("import", json.dumps({"status": "skipped"}))

    async def test_first_import_starts_by_itself(self) -> None:
        import asyncio

        self.web.app.store._connection.execute("DELETE FROM library_state")
        await asyncio.wait_for(self.web.app.library_import_loop(), 10)
        self.assertEqual("done", json.loads(self.web.app.store.library_state("import"))["status"])
        self.assertEqual(2, len(self.web.app.store.library_entries()))

    async def upload(self, name, colour, session=None, variant="classic"):
        return await self.call("POST", f"/api/skin-library?name={name}&variant={variant}", png(colour),
                               raw=True, session=session)

    async def test_import_players_skins(self) -> None:
        state = await self.web.app.import_library()
        self.assertEqual("done", state["status"], state)
        self.assertEqual((4, 3, 2, 3), (state["players"], state["found"], state["added"], state["copies"]))
        await self.login("steve", "pw-steve")
        _, library, _ = await self.call("GET", "/api/skin-library")
        self.assertEqual(["Alex", "Opal"], [e["name"] for e in library["entries"]])  # Opal and Steve share one skin
        self.assertIsNone(library["import"])                       # players do not see the import state
        _, skins, _ = await self.call("GET", "/api/skins")
        self.assertEqual(1, len(skins["copies"]))
        self.assertTrue(skins["copies"][0]["signed"])
        self.assertEqual("steve-skin", skins["copies"][0]["label"])
        again = await self.web.app.import_library()
        self.assertEqual((0, 0), (again["added"], again["copies"]))  # nothing twice

    async def test_library_upload_save_and_delete(self) -> None:
        await self.login("steve", "pw-steve")
        status, first, _ = await self.upload("红色骑士", (200, 0, 0, 255))
        self.assertEqual(200, status, first)
        self.assertEqual(409, (await self.upload("红色骑士", (0, 0, 200, 255)))[0])     # name taken
        self.assertEqual(409, (await self.upload("另一个", (200, 0, 0, 255)))[0])       # same content
        self.assertEqual(400, (await self.upload("x", (1, 1, 1, 255)))[0])
        async with self.session.get(f"{self.base}/api/skin-library/{first['id']}.png?download=1") as response:
            self.assertEqual(200, response.status)
            self.assertIn("attachment", response.headers["Content-Disposition"])
            self.assertTrue((await response.read()).startswith(b"\x89PNG"))
        status, saved, _ = await self.call("POST", f"/api/skin-library/{first['id']}/save")
        self.assertEqual(200, status, saved)
        self.assertEqual(409, (await self.call("POST", f"/api/skin-library/{first['id']}/save"))[0])
        # a copy back into the library
        _, skins, _ = await self.call("GET", "/api/skins")
        copy = skins["copies"][0]["id"]
        self.assertEqual(200, (await self.call("POST", "/api/skin-library/from-copy", {"copy": copy, "name": "我的皮肤"}))[0])

        alex = self.client()
        await self.login("opal", "pw-opal", session=alex)
        _, library, _ = await self.call("GET", "/api/skin-library", session=alex)
        entry = next(e for e in library["entries"] if e["name"] == "红色骑士")
        self.assertTrue(entry["canDelete"])
        # Steve can only ask; Opal (OP) rejects, then deletes
        status, answer, _ = await self.call("POST", f"/api/skin-library/{first['id']}/delete", {"reason": "不要了"})
        self.assertTrue(answer["requested"])
        _, library, _ = await self.call("GET", "/api/skin-library", session=alex)
        self.assertEqual(1, library["pending"])
        await self.call("POST", f"/api/skin-library/{first['id']}/reject", {}, session=alex)
        self.assertEqual(403, (await self.call("POST", f"/api/skin-library/{first['id']}/reject", {}))[0])
        _, answer, _ = await self.call("POST", f"/api/skin-library/{first['id']}/delete", {}, session=alex)
        self.assertTrue(answer["deleted"])
        self.assertEqual(404, (await self.call("GET", f"/api/skin-library/{first['id']}.png"))[0])
        await alex.close()

    async def test_apply_copy_to_chosen_servers_reuses_the_signature(self) -> None:
        await self.login("steve", "pw-steve")
        _, skins, _ = await self.call("GET", "/api/skins")
        copy = skins["copies"][0]["id"]
        self.minecraft.requests.clear()
        status, result, _ = await self.call("POST", f"/api/skins/{copy}/activate", {"servers": ["creative"]})
        self.assertEqual(200, status, result)
        applies = [d for a, d in self.minecraft.requests if a == "web.skin.apply"]
        self.assertEqual(["creative"], [d["server"] for d in applies])
        self.assertNotIn("value", applies[0])                      # first time: MineSkin signs it
        self.minecraft.requests.clear()
        _, result, _ = await self.call("POST", f"/api/skins/{copy}/activate", {"servers": "all"})
        applies = [d for a, d in self.minecraft.requests if a == "web.skin.apply"]
        self.assertEqual(["survival", "creative"], [d["server"] for d in applies])
        self.assertEqual({"signed-value"}, {d["value"] for d in applies})   # the signature is reused
        _, skins, _ = await self.call("GET", "/api/skins")
        self.assertEqual(["survival", "creative"], skins["copies"][0]["servers"])
        self.assertEqual(404, (await self.call("POST", f"/api/skins/{copy}/activate", {"servers": ["nope"]}))[0])

    async def test_https_settings_owner_only(self) -> None:
        await self.login("opal", "pw-opal")
        self.assertEqual(403, (await self.call("GET", "/api/admin/https"))[0])
        boss = self.client()
        await self.login("boss", "pw-boss", session=boss)
        status, settings, _ = await self.call("GET", "/api/admin/https", session=boss)
        self.assertEqual(200, status, settings)
        self.assertEqual("self_signed", settings["mode"])
        self.assertNotIn("token", json.dumps(settings).replace("tokenSet", ""))
        status, result, _ = await self.call("PUT", "/api/admin/https", {
            "mode": "self_signed", "hostnames": "localhost\nmc.example.org", "validityDays": 5475,
            "renewBeforeDays": 10, "useRouteProxy": True}, session=boss)
        self.assertEqual(200, status, result)
        self.assertEqual(["localhost", "mc.example.org"], result["hostnames"])
        written = load_yaml(self.web.context.config_path)
        self.assertEqual(["localhost", "mc.example.org"], written["https"]["hostnames"])
        self.assertEqual(10, written["https"]["renew_before_days"])
        self.assertEqual(("localhost", "mc.example.org"), self.web.certs.options.hostnames)
        # the running site already serves the new certificate
        import asyncio
        import ssl

        from cryptography import x509

        pem = await asyncio.to_thread(ssl.get_server_certificate, ("127.0.0.1", self.port))
        names = x509.load_pem_x509_certificate(pem.encode()).extensions.get_extension_for_class(
            x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        self.assertIn("mc.example.org", names)
        # a failing Cloudflare request keeps the old settings
        status, answer, _ = await self.call("PUT", "/api/admin/https", {
            "mode": "files", "hostnames": "", "certFile": "certs/missing.pem", "keyFile": "certs/missing.key"}, session=boss)
        self.assertEqual(400, status)
        self.assertIn("设置未保存", answer["error"])
        self.assertEqual("self_signed", load_yaml(self.web.context.config_path)["https"]["mode"])
        _, audit, _ = await self.call("GET", "/api/audit", session=boss)
        self.assertIn("https.change", json.dumps(audit))
        await boss.close()

    async def test_inspect_package(self) -> None:
        await self.login("steve", "pw-steve")
        data = aes_zip({"files/生存服/playerdata/u.dat": PLAYER, "说明.txt": "hi".encode()}, "pw-steve")
        form = aiohttp.FormData()
        form.add_field("password", "pw-steve")
        form.add_field("file", data, filename="p.zip", content_type="application/zip")
        async with self.session.post(self.base + "/api/exports/inspect", data=form,
                                     headers={"X-Requested-With": "mcweb"}) as response:
            result = await response.json()
        self.assertEqual(200, response.status, result)
        self.assertEqual(2, result["count"])
        self.assertEqual(20.0, result["files"][0]["tree"]["v"]["Health"]["v"])
        form = aiohttp.FormData()
        form.add_field("password", "wrong")
        form.add_field("file", data, filename="p.zip", content_type="application/zip")
        async with self.session.post(self.base + "/api/exports/inspect", data=form,
                                     headers={"X-Requested-With": "mcweb"}) as response:
            self.assertEqual(400, response.status)
            self.assertIn("密码", (await response.json())["error"])
        self.assertEqual([], list((__import__("tests.support", fromlist=["module"]).module(self.core, "export").queue.folder / "inspect").iterdir()))   # nothing kept


# Only the tests above; the inherited website tests already run in test_web_basics.
for _name in dir(WebsiteTest):
    if _name.startswith("test_") and _name not in Website150Test.__dict__:
        setattr(Website150Test, _name, None)


if __name__ == "__main__":
    unittest.main()

