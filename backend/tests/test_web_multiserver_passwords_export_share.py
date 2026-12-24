"""1.3.0: plugin settings pushed by the backend, multi-server website,
data exports, file sharing, password changes and the sensitive-operation log."""
import tempfile
import unittest
from pathlib import Path

from tests.support import build_service  # noqa: F401  (adds modules_src to sys.path)
from tests.test_mcserver_unbound_scope import settings
from tests.test_mcserver_service import FakeMatrixClient, FakeWebSocket
from module_mcserver.connection.protocol import encode, make_envelope


class PluginSettingsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.service = build_service(settings(root), root)
        self.service.matrix_client = FakeMatrixClient()
        self.service.context.config["plugin_settings"] = {
            "global": {"events": {"advancement": False}, "message-format": {"chat": "G {message}"},
                       "bridge": {"token": "nope"}},
            "servers": {"lobby": {"events": {"player-chat": False}, "message-format": {"chat": "L {message}"},
                                  "rooms": {"death": "!deaths:example.org"}}},
        }
        self.service.database.save_server("lobby", "登录服", "hash-a", "main")
        self.socket = FakeWebSocket()
        self.service.servers = {"lobby": self.socket}
        self.service.connection_token_hashes = {"lobby": "hash-a"}

        async def ensure_room(reference):
            return reference
        self.service.context.ensure_room = ensure_room

    def tearDown(self) -> None:
        self.service.database.close()
        self.directory.cleanup()

    async def hello(self, source: str) -> dict:
        envelope = make_envelope("hello", {
            "serverName": "登录服", "pluginVersion": "1.3.0", "features": ["bridge_policy", "module_request"],
            "settingsSource": source, "rooms": {"death": "!plugin-deaths:example.org"},
        }, "lobby")
        await self.service._process_minecraft_message(self.socket, encode(envelope), "lobby")
        return next(m for m in self.socket.sent if m["type"] == "bridge_policy")["payload"]

    async def test_global_then_server_settings_are_pushed_without_foreign_sections(self) -> None:
        policy = await self.hello("plugin")
        self.assertEqual({
            "events": {"advancement": False, "player-chat": False},
            "message-format": {"chat": "L {message}"},
            "rooms": {"death": "!deaths:example.org"},
        }, policy["settings"])
        self.assertIn("unboundPlayers", policy)
        # The plugin keeps its own rooms unless it follows the backend.
        self.assertEqual("!plugin-deaths:example.org", self.service._room_for("lobby", "death"))

    async def test_backend_rooms_win_when_the_plugin_follows_the_backend(self) -> None:
        await self.hello("backend")
        self.assertEqual("!deaths:example.org", self.service._room_for("lobby", "death"))

    async def test_other_servers_get_only_the_global_part(self) -> None:
        self.assertEqual({"events": {"advancement": False}, "message-format": {"chat": "G {message}"}},
                         self.service.plugin_settings_for("survival"))


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- website

import asyncio  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402

import aiohttp  # noqa: E402

from tests.test_web_basics import FakeMinecraft, WebsiteTest  # noqa: E402


class NetworkMinecraft(FakeMinecraft):
    """A BungeeCord-style network: lobby (AuthMe) + survival (game data)."""

    def __init__(self) -> None:
        super().__init__()
        self.lobby = {"AuthMe": "5.7.0", "PlaceholderAPI": "2.11.6"}
        self.calls: list[tuple[str, str]] = []

    def servers(self):
        return [
            {"serverId": "survival", "displayName": "生存服", "pluginVersion": "1.3.0", "platform": "Paper",
             "features": ["bridge_policy", "module_request"], "integrations": self.integrations},
            {"serverId": "lobby", "displayName": "登录服", "pluginVersion": "1.3.0", "platform": "Paper",
             "features": ["bridge_policy", "module_request"], "integrations": self.lobby},
        ]

    async def request(self, server_id, action, data, timeout=10):
        self.calls.append((server_id, action))
        if action in {"web.auth", "web.password.change"} and server_id != "lobby":
            raise AssertionError(f"{action} must go to the authentication server")
        result = await super().request(server_id, action, data, timeout)
        if action == "web.player" and "placeholders" in result:
            result["placeholders"] = {k: f"{v}@{server_id}" for k, v in result["placeholders"].items()}
        return result


class FeatureBase(unittest.IsolatedAsyncioTestCase):
    client = WebsiteTest.client
    call = WebsiteTest.call
    login = WebsiteTest.login
    asyncTearDown = WebsiteTest.asyncTearDown

    async def asyncSetUp(self) -> None:
        from dataclasses import replace

        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.core = __import__("tests.support", fromlist=["build_core"]).build_core(settings(root), root)
        self.minecraft = NetworkMinecraft()
        self.core.services["minecraft"] = self.minecraft
        from tests.support import module
        self.web = module(self.core, "MCwebsite")
        from tests.test_web_basics import free_port
        self.port = free_port()
        self.web.options = replace(
            self.web.options, host="127.0.0.1", port=self.port, owners=frozenset({"boss"}), management=__import__("tests.test_web_basics", fromlist=["x"]).OLD_MANAGEMENT,
            server_id="lobby", vanilla_textures=False, export_step_delay=0, export_cooldown_seconds=600,
        )
        self.web.certs.options = self.web.options.https
        await self.web.start()
        from tests.test_web_basics import start_split_modules
        self.split_modules = await start_split_modules(self.core)
        self.export = module(self.core, "export")
        self.base = f"https://127.0.0.1:{self.port}"
        self.session = self.client()

    async def wait_job(self, job_id, session=None):
        for _ in range(200):
            _, data, _ = await self.call("GET", "/api/exports", session=session)
            job = next(j for j in data["jobs"] if j["id"] == job_id)
            if job["status"] not in ("queued", "running"):
                return job
            await asyncio.sleep(0.05)
        raise AssertionError("export did not finish")


class MultiServerTest(FeatureBase):
    async def test_auth_on_lobby_data_from_every_server(self) -> None:
        self.assertEqual(200, (await self.login("steve", "pw-steve"))[0])
        _, account, _ = await self.call("GET", "/api/widget/account")
        by_server = {s["id"]: s for s in account["servers"]}
        self.assertEqual("登录服", account["authServer"])
        self.assertEqual(["lobby", "survival"], [s["id"] for s in account["servers"]])  # auth server first
        self.assertTrue(by_server["survival"]["placeholders"]["等级"].endswith("@survival"))
        self.assertIn("余额", by_server["survival"]["placeholders"])   # XConomy only on survival
        self.assertNotIn("余额", by_server["lobby"]["placeholders"])
        # Widgets requiring a plugin appear when any server has it.
        _, me, _ = await self.call("GET", "/api/me")
        self.assertIn("skin", [w["id"] for w in me["widgets"]])
        status, data, _ = await self.call("GET", "/api/inventory?server=survival")
        self.assertEqual((200, "survival"), (status, data["server"]["id"]))
        self.assertEqual(404, (await self.call("GET", "/api/inventory?server=nope"))[0])
        _, server_widget, _ = await self.call("GET", "/api/widget/server")
        self.assertEqual(2, len(server_widget["servers"]))


class PasswordAuditTest(FeatureBase):
    async def test_player_changes_own_password_and_other_sessions_end(self) -> None:
        await self.login("steve", "pw-steve")
        other = self.client()
        await self.login("steve", "pw-steve", session=other)
        self.assertEqual(401, (await self.call("POST", "/api/password", {"old": "bad", "new": "newpass1"}))[0])
        status, error, _ = await self.call("POST", "/api/password", {"old": "pw-steve", "new": "unsafe123"})
        self.assertEqual((400, "这个密码太常见，请换一个"), (status, error["error"]))
        self.assertEqual(400, (await self.call("POST", "/api/password", {"old": "pw-steve", "new": "123"}))[0])
        status, result, _ = await self.call("POST", "/api/password", {"old": "pw-steve", "new": "newpass1"})
        self.assertEqual((200, 1), (status, result["loggedOutSessions"]))
        self.assertEqual("newpass1", self.minecraft.passwords["steve"])
        self.assertEqual(401, (await self.call("GET", "/api/me", session=other))[1].get("loggedIn") and 0 or 401)
        _, me, _ = await self.call("GET", "/api/me", session=other)
        self.assertFalse(me["loggedIn"])
        await other.close()
        _, entries, _ = await self.call("GET", "/api/audit?scope=mine")
        actions = [(e["action"], e["ok"]) for e in entries["entries"]]
        self.assertIn(("password.self", True), actions)
        self.assertIn(("password.self", False), actions)
        self.assertEqual(403, (await self.call("GET", "/api/audit?scope=all"))[0])
        self.assertEqual(403, (await self.call("DELETE", "/api/audit", {"before": "2100-01-01"}))[0])

    async def test_admin_password_changes_and_owner_only_deletion(self) -> None:
        op = self.client()
        await self.login("opal", "pw-opal", session=op)
        self.assertEqual(401, (await self.call("POST", "/api/admin/password", {"player": "opal", "new": "x"},
                                               session=self.session))[0])  # not logged in
        await self.login("steve", "pw-steve")
        self.assertEqual(403, (await self.call("POST", "/api/admin/password", {"player": "opal", "new": "x"}))[0])
        # 2.5.0: only an elevated owner sets someone else's password without the old one
        status, error, _ = await self.call("POST", "/api/admin/password", {"player": "Steve", "new": "reset123"}, session=op)
        self.assertEqual(403, status)
        self.assertNotEqual("reset123", self.minecraft.passwords["steve"])
        _, log, _ = await self.call("GET", "/api/audit?scope=all", session=op)
        self.assertFalse(log["canDelete"])
        self.assertEqual(403, (await self.call("DELETE", "/api/audit", {"before": "2100-01-01"}, session=op))[0])
        await op.close()
        admin = self.client()
        await self.login("boss", "pw-boss", session=admin)
        status, _, _ = await self.call("POST", "/api/admin/password", {"player": "Steve", "new": "reset123"}, session=admin)
        self.assertEqual(200, status)
        self.assertEqual("reset123", self.minecraft.passwords["steve"])
        await admin.close()
        # The player sees the change made to their account.
        await self.login("steve", "reset123")
        _, mine, _ = await self.call("GET", "/api/audit?scope=mine")
        self.assertEqual(["password.admin"], [e["action"] for e in mine["entries"]])
        owner = self.client()
        await self.login("boss", "pw-boss", session=owner)
        status, result, _ = await self.call("DELETE", "/api/audit", {"before": "2100-01-01"}, session=owner)
        self.assertEqual(200, status)
        self.assertGreaterEqual(result["removed"], 2)   # the password change + the owner elevations
        _, log, _ = await self.call("GET", "/api/audit?scope=all", session=owner)
        self.assertEqual(["audit.delete"], [e["action"] for e in log["entries"]])  # the deletion is recorded
        await owner.close()


class ExportTest(FeatureBase):
    async def test_generated_password_package_with_sources(self) -> None:
        import pyzipper

        await self.login("steve", "pw-steve")
        status, created, _ = await self.call("POST", "/api/exports", {
            "contents": ["account", "placeholders", "inventory", "files", "website"],
            "formats": ["json", "csv", "txt"], "passwordMode": "generated"})
        self.assertEqual(200, status)
        password = created["password"]
        self.assertEqual(16, len(password))
        # One task at a time.
        self.assertEqual(409, (await self.call("POST", "/api/exports", {
            "contents": ["account"], "passwordMode": "generated"}))[0])
        job = await self.wait_job(created["job"]["id"])
        self.assertEqual(("done", 100), (job["status"], job["progress"]))
        async with self.session.get(self.base + f"/api/exports/{job['id']}/download") as response:
            self.assertEqual(200, response.status)
            self.assertIn("filename*=UTF-8''", response.headers["Content-Disposition"])
            data = await response.read()
        with pyzipper.AESZipFile(io.BytesIO(data)) as archive:
            with self.assertRaises(RuntimeError):
                archive.read("MANIFEST.json")   # encrypted
            archive.setpassword(password.encode())
            names = set(archive.namelist())
            manifest = json.loads(archive.read("MANIFEST.json"))
            self.assertIn("servers/survival/files/world/playerdata/uuid-steve.dat", names)
            self.assertEqual(40000, len(archive.read("servers/survival/files/world/playerdata/uuid-steve.dat")))
            self.assertIn("servers/lobby/placeholders.csv", names)
            self.assertIn("website/sensitive-operations.json", names)
            readme = archive.read("说明.txt").decode("utf-8")
        sources = {f["path"]: f["source"] for f in manifest["files"]}
        self.assertEqual(("plugin", "survival", "web.files.read"),
                         tuple(sources["servers/survival/files/world/playerdata/uuid-steve.dat"][k]
                               for k in ("type", "server", "request")))
        self.assertIn("AES-256", readme)
        # Cooldown after a finished task.
        status, error, _ = await self.call("POST", "/api/exports", {"contents": ["account"], "passwordMode": "generated"})
        self.assertEqual(429, status)
        self.assertIn("冷却", error["error"])
        # Only the owner of the package can download it.
        other = self.client()
        await self.login("opal", "pw-opal", session=other)
        async with other.get(self.base + f"/api/exports/{job['id']}/download") as response:
            self.assertEqual(404, response.status)
        await other.close()
        _, mine, _ = await self.call("GET", "/api/audit?scope=mine")
        self.assertEqual({"export.create", "export.download"}, {e["action"] for e in mine["entries"]})

    async def test_authme_password_mode_and_expiry(self) -> None:
        await self.login("steve", "pw-steve")
        status, _, _ = await self.call("POST", "/api/exports", {
            "contents": ["account"], "passwordMode": "authme", "password": "wrong"})
        self.assertEqual(401, status)
        status, created, _ = await self.call("POST", "/api/exports", {
            "contents": ["account"], "passwordMode": "authme", "password": "pw-steve"})
        self.assertEqual((200, None), (status, created["password"]))
        job = await self.wait_job(created["job"]["id"])
        self.assertEqual("done", job["status"])
        # Past keep_hours the package is removed by the purge loop.
        self.export.store.update_export(job["id"], expires=1)
        self.assertEqual(1, self.export.queue.purge())
        async with self.session.get(self.base + f"/api/exports/{job['id']}/download") as response:
            self.assertEqual(410, response.status)
        self.assertEqual([], list((self.export.queue.folder).glob("*.zip")))


class ShareTest(FeatureBase):
    async def upload(self, session, path, content=b"hello", **fields):
        filename = fields.pop("filename", "PCL2.exe")
        form = aiohttp.FormData()
        for key, value in fields.items():
            form.add_field(key, value)
        form.add_field("tag", path)
        form.add_field("file", content, filename=filename)
        async with session.post(self.base + "/api/share/files", data=form,
                                headers={"X-Requested-With": "mcweb"}) as response:
            return response.status, await response.json()

    async def test_upload_browse_filter_download(self) -> None:
        op = self.client()
        await self.login("opal", "pw-opal", session=op)
        self.assertEqual(400, (await self.upload(op, "客户端/电脑/java/PCL"))[0])  # description missing
        status, created = await self.upload(op, "客户端/电脑/java/PCL", description="启动器", version="2.8")
        self.assertEqual(200, status)
        status, _ = await self.upload(op, "资源包", b"x" * 300, description="材质", title="材质包 v1",
                                      filename="textures.zip")
        self.assertEqual(200, status)
        # Tag names are unique across the tree.
        status, error = await self.upload(op, "服务端/java", description="冲突")
        self.assertEqual(400, status)
        self.assertIn("java", error["error"])
        stored = self.web.app.share_root / "客户端" / "电脑" / "java" / "PCL" / "PCL2.exe"
        self.assertTrue(stored.is_file())
        await self.login("steve", "pw-steve")
        _, listing, _ = await self.call("GET", "/api/share?sort=size&order=desc")
        self.assertEqual(["材质包 v1", "PCL2"], [f["title"] for f in listing["files"]])
        self.assertFalse(listing["canManage"])
        client_tag = next(t["id"] for t in listing["tags"] if t["name"] == "客户端")
        _, under, _ = await self.call("GET", f"/api/share?tag={client_tag}")
        self.assertEqual(["PCL2"], [f["title"] for f in under["files"]])   # descendants included
        self.assertEqual("客户端/电脑/java/PCL", under["files"][0]["tagPath"])
        _, found, _ = await self.call("GET", "/api/share?q=启动器")
        self.assertEqual(1, len(found["files"]))
        _, by_ext, _ = await self.call("GET", "/api/share?ext=exe&uploader=opal")
        self.assertEqual(1, len(by_ext["files"]))
        async with self.session.get(self.base + f"/api/share/files/{created['id']}/download",
                                    headers={"Range": "bytes=1-3"}) as response:
            self.assertEqual((206, b"ell"), (response.status, await response.read()))
        self.assertEqual(403, (await self.upload(self.session, "x", description="y"))[0])
        guest = self.client()
        await self.call("POST", "/api/guest", session=guest)
        self.assertEqual(403, (await self.call("GET", "/api/share", session=guest))[0])
        await guest.close()
        # Moving to another tag moves the file on disk; deleting removes it.
        self.assertEqual(200, (await self.call("PATCH", f"/api/share/files/{created['id']}",
                                               {"tag": "客户端/电脑/java/HMCL"}, session=op))[0])
        self.assertFalse(stored.exists())
        self.assertTrue((self.web.app.share_root / "客户端" / "电脑" / "java" / "HMCL" / "PCL2.exe").is_file())
        pcl = next(t["id"] for t in (await self.call("GET", "/api/share", session=op))[1]["tags"] if t["name"] == "PCL")
        self.assertEqual(200, (await self.call("DELETE", f"/api/share/tags/{pcl}", session=op))[0])
        self.assertEqual(200, (await self.call("DELETE", f"/api/share/files/{created['id']}", session=op))[0])
        _, log, _ = await self.call("GET", "/api/audit?scope=all", session=op)
        self.assertEqual({"share.upload", "share.edit", "share.delete", "share.tag"},
                         {e["action"] for e in log["entries"]})
        await op.close()


class CompressedAssetTest(FeatureBase):
    async def test_gz_assets_are_sent_compressed_or_unpacked(self) -> None:
        import gzip

        target = self.web.app.web_root / "assets" / "vendor" / "test.js"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.with_name("test.js.gz").write_bytes(gzip.compress(b"console.log(1)"))
        async with self.session.get(self.base + "/assets/vendor/test.js") as response:
            self.assertEqual(("gzip", b"console.log(1)"), (response.headers.get("Content-Encoding"), await response.read()))
        async with self.session.get(self.base + "/assets/vendor/test.js",
                                    headers={"Accept-Encoding": "identity"}, auto_decompress=False) as response:
            self.assertEqual((None, b"console.log(1)"), (response.headers.get("Content-Encoding"), await response.read()))
        self.assertEqual(404, (await self.call("GET", "/assets/../website.db"))[0])


class BackendRootTest(unittest.TestCase):
    """Files moved into packages must still find backend/ (the install folder)."""

    def test_default_paths_point_at_the_backend_folder(self) -> None:
        from app.config.settings import default_config_path
        from app.core.layout import backend_root as layout_root
        from app.updates.shell import backend_root as update_root

        backend = Path(__file__).resolve().parent.parent
        self.assertTrue((backend / "requirements.txt").is_file())
        self.assertEqual(backend, layout_root())
        self.assertEqual(backend, update_root())
        self.assertEqual(backend / "config.yml", default_config_path())
        import os
        os.environ.pop("MATRIX_BRIDGE_CONFIG", None)
        from app.core.layout import Layout
        self.assertEqual(backend, Layout.detect().root)
