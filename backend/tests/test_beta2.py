"""0.5.0-beta.2: server skins for avatars, route-following HTTP, self-update."""
import asyncio
import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import aiohttp
from nio import UploadResponse
from PIL import Image

from app import selfupdate
import tests.support  # noqa: F401
from module_mcserver.avatars.manager import AvatarManager, texture_hash_from_url
from app.database import Database
from app.network import RouteSessions
from app.updates.shell import SelfUpdater, UpdateError, install, read_release_zip
from app.updates import ReleaseAsset, ReleaseInfo

HASH_A = "a" * 64
HASH_B = "b" * 64


def skin_png() -> bytes:
    output = io.BytesIO()
    Image.new("RGBA", (64, 64), (10, 20, 30, 255)).save(output, format="PNG")
    return output.getvalue()


class FakeUploadClient:
    def __init__(self) -> None:
        self.uploads = 0

    async def upload(self, data_provider, **kwargs):
        self.uploads += 1
        return UploadResponse(f"mxc://example.org/u{self.uploads}"), None


class AvatarSourceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.database = Database(root / "bridge.db")
        self.client = FakeUploadClient()
        self.manager = AvatarManager(self.database, self.client, root / "avatars", 8)
        self.manager.avatar_directory.mkdir()
        self.manager._started = True
        self.manager.default_mxc_uri = "mxc://example.org/steve"
        self.fetched: list[str] = []
        self.mojang_calls: list[str] = []

        async def fake_bytes(url: str) -> bytes:
            self.fetched.append(url)
            return skin_png()

        async def fake_mojang(player_id: str):
            self.mojang_calls.append(player_id)
            raise RuntimeError("没有这个正版账号")

        self.manager._get_bytes = fake_bytes
        self.manager._fetch_skin = fake_mojang

    async def asyncTearDown(self) -> None:
        await self.manager.close()
        self.database.close()
        self.directory.cleanup()

    async def settle(self) -> None:
        for _ in range(5):
            await asyncio.sleep(0)
        await asyncio.gather(*self.manager._refresh_tasks.values(), return_exceptions=True)

    def test_texture_hash_only_from_trusted_host(self) -> None:
        self.assertEqual(HASH_A, texture_hash_from_url(f"http://textures.minecraft.net/texture/{HASH_A}"))
        self.assertIsNone(texture_hash_from_url(f"https://evil.example/texture/{HASH_A}"))
        self.assertIsNone(texture_hash_from_url(None))

    async def test_server_skin_is_preferred_and_mojang_is_not_asked(self) -> None:
        url = f"http://textures.minecraft.net/texture/{HASH_A}"
        self.assertEqual("mxc://example.org/steve", self.manager.avatar_for("Alex", url))
        await self.settle()
        self.assertEqual([f"https://textures.minecraft.net/texture/{HASH_A}"], self.fetched)
        record = self.database.get_player_avatar("alex")
        self.assertEqual(("server", HASH_A, "mxc://example.org/u1"),
                         (record.source, record.texture_hash, record.mxc_uri))
        # Later events, even without a texture (e.g. join before
        # SkinsRestorer applied it), keep the server skin.
        self.assertEqual("mxc://example.org/u1", self.manager.avatar_for("Alex", url))
        self.assertEqual("mxc://example.org/u1", self.manager.avatar_for("Alex"))
        await self.settle()
        self.assertEqual([], self.mojang_calls)

    async def test_same_texture_is_reused_across_players(self) -> None:
        url = f"http://textures.minecraft.net/texture/{HASH_A}"
        self.manager.avatar_for("Alex", url)
        await self.settle()
        self.assertEqual("mxc://example.org/u1", self.manager.avatar_for("Bob", url))
        self.assertEqual(1, self.client.uploads)

    async def test_changed_server_skin_is_refetched(self) -> None:
        self.manager.avatar_for("Alex", f"http://textures.minecraft.net/texture/{HASH_A}")
        await self.settle()
        self.manager.avatar_for("Alex", f"http://textures.minecraft.net/texture/{HASH_B}")
        await self.settle()
        self.assertEqual(HASH_B, self.database.get_player_avatar("alex").texture_hash)

    async def test_without_server_skin_mojang_then_steve_with_backoff(self) -> None:
        self.assertEqual("mxc://example.org/steve", self.manager.avatar_for("Offline"))
        await self.settle()
        self.assertEqual(["Offline"], self.mojang_calls)
        # A failed lookup is not repeated on every message.
        self.assertEqual("mxc://example.org/steve", self.manager.avatar_for("Offline"))
        await self.settle()
        self.assertEqual(["Offline"], self.mojang_calls)

    async def test_weekly_refresh_skips_server_skins(self) -> None:
        self.manager.avatar_for("Alex", f"http://textures.minecraft.net/texture/{HASH_A}")
        await self.settle()
        await self.manager._refresh_all_cached_players()
        self.assertEqual([], self.mojang_calls)


class RouteSessionsTest(unittest.IsolatedAsyncioTestCase):
    async def test_falls_back_only_on_network_errors(self) -> None:
        monitor = SimpleNamespace(candidates=lambda: ["socks5://127.0.0.1:1", None])
        sessions = RouteSessions(monitor, timeout_seconds=1, user_agent="t")
        tried = []

        async def action(session):
            proxy = next(p for p, s in sessions._sessions.items() if s is session)
            tried.append(proxy)
            if proxy is not None:
                raise aiohttp.ClientConnectionError("proxy down")
            return "ok"

        try:
            self.assertEqual("ok", await sessions.request(action))
            self.assertEqual(["socks5://127.0.0.1:1", None], tried)

            async def http_error(session):
                raise RuntimeError("HTTP 404")

            with self.assertRaises(RuntimeError):
                await sessions.request(http_error)
        finally:
            await sessions.close()

    def test_monitor_candidates_order(self) -> None:
        from app.network import RouteMonitor, RouteResult
        monitor = RouteMonitor(
            "https://matrix.example.org", interval_seconds=120, probe_timeout_seconds=5,
            switch_margin_ms=50, include_direct=True, scan_host="127.0.0.1",
            ports=(), extra_proxies=(), log_each_scan=False,
        )
        monitor.current = "http://127.0.0.1:7890"
        monitor.results = [
            RouteResult("http://127.0.0.1:7890", 50),
            RouteResult(None, None, "超时"),
            RouteResult("socks5://127.0.0.1:1080", 90),
        ]
        self.assertEqual(
            ["http://127.0.0.1:7890", "socks5://127.0.0.1:1080", None], monitor.candidates()
        )


def make_zip(version: str, top: str = "matrix-chat-bridge-backend-x", extra=None) -> bytes:
    files = {
        "app/__init__.py": f'__version__ = "{version}"\n',
        "app/__main__.py": "print('new')\n",
        "requirements.txt": "PyYAML==6.0.3\n",
        "start.bat": "@echo off\r\nrem new\r\n",
        "start.sh": "#!/bin/sh\necho new\n",
        "config.yml": "should: never be written\n",
        **(extra or {}),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files.items():
            archive.writestr(f"{top}/{name}" if top else name, content)
    return output.getvalue()


class SelfUpdateTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "app").mkdir()
        (self.root / "app" / "__init__.py").write_text('__version__ = "1.0.0"\n')
        (self.root / "app" / "__main__.py").write_text("print('old')\n")
        (self.root / "app" / "obsolete.py").write_text("x = 1\n")
        (self.root / "requirements.txt").write_text("PyYAML==6.0.3\n")
        (self.root / "start.bat").write_text("@echo off\r\nrem old\r\n")
        (self.root / "config.yml").write_text("secret: keep\n")
        (self.root / "data").mkdir()
        (self.root / "data" / "bridge.db").write_bytes(b"db")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_install_replaces_code_keeps_config_and_stages_launcher(self) -> None:
        files = read_release_zip(make_zip("1.1.0"))
        self.assertNotIn("config.yml", files)
        result = install(self.root, files, "1.0.0")
        self.assertEqual("1.1.0", result.version)
        self.assertIn("new", (self.root / "app" / "__main__.py").read_text())
        self.assertEqual("secret: keep\n", (self.root / "config.yml").read_text())
        self.assertEqual(b"db", (self.root / "data" / "bridge.db").read_bytes())
        # The running launcher is left alone; the new one waits beside it.
        self.assertIn("old", (self.root / "start.bat").read_text())
        self.assertIn("new", (self.root / "start.bat.new").read_text())
        self.assertEqual(["start.bat"], result.staged_launchers)
        # start.sh did not exist, so it is written directly.
        self.assertTrue((self.root / "start.sh").is_file())
        self.assertFalse((self.root / "app" / "obsolete.py").exists())
        self.assertEqual(["app/obsolete.py"], result.removed)
        self.assertTrue((result.backup_dir / "app" / "__main__.py").is_file())
        self.assertFalse(result.requirements_changed)

    def test_zip_without_top_folder_and_unsafe_paths(self) -> None:
        self.assertIn("app/__main__.py", read_release_zip(make_zip("1.1.0", top="")))
        with self.assertRaises(UpdateError):
            read_release_zip(make_zip("1.1.0", extra={"../evil.py": "x"}))
        with self.assertRaises(UpdateError):
            read_release_zip(b"not a zip")

    async def test_install_latest_verifies_digest_and_version(self) -> None:
        data = make_zip("1.1.0")
        good = "sha256:" + hashlib.sha256(data).hexdigest()

        def release(digest: str, tag: str = "v1.1.0") -> ReleaseInfo:
            return ReleaseInfo(tag, "https://github.com/x/y/releases/tag/" + tag, True, (
                ReleaseAsset("matrix-chat-bridge-backend-1.1.0.zip",
                             "https://example.org/b.zip", len(data), digest),
            ))

        checker = SimpleNamespace()
        updater = SelfUpdater(checker, None, "1.0.0", root=self.root)

        async def download(url):
            return data

        updater._download = download
        with mock.patch.dict("os.environ", {selfupdate.LAUNCHER_ENV: "start.bat"}), \
                mock.patch.object(SelfUpdater, "restart_supported", return_value=(True, "")):
            async def latest_bad(force=False):
                return release("sha256:" + "0" * 64)
            checker.latest = latest_bad
            with self.assertRaises(UpdateError):
                await updater.install_latest()
            self.assertIn("old", (self.root / "app" / "__main__.py").read_text())

            async def latest_mismatch(force=False):
                return release(good, tag="v1.2.0")
            checker.latest = latest_mismatch
            with self.assertRaises(UpdateError):
                await updater.install_latest()

            async def latest_good(force=False):
                return release(good)
            checker.latest = latest_good
            result = await updater.install_latest()
            self.assertEqual("1.1.0", result.version)
            self.assertIn("new", (self.root / "app" / "__main__.py").read_text())

            updater.current_version = "1.1.0"
            self.assertIsNone(await updater.install_latest())


class PluginVersionTest(unittest.TestCase):
    def test_outdated_plugin_is_reported_once_per_release(self) -> None:
        from module_mcserver.core.module import MinecraftModule as MatrixBridgeService
        service = SimpleNamespace(
            server_hello={"survival": {"pluginVersion": "0.5.0-beta.1"},
                          "creative": {"pluginVersion": "0.5.0-beta.2"}},
            update_notified=set(),
        )
        release = ReleaseInfo("v0.5.0-beta.2", "https://example.org", True, (
            ReleaseAsset("matrix-chat-bridge-0.5.0-beta.2.jar", "https://example.org/p.jar", 1, ""),
            ReleaseAsset("matrix-chat-bridge-backend-0.5.0-beta.2.zip", "https://example.org/b.zip", 1, ""),
        ))
        warn = MatrixBridgeService._warn_if_plugin_outdated
        with self.assertLogs("matrix_bridge", level="WARNING") as logs:
            warn(service, "survival", release, once=True)
            warn(service, "survival", release, once=True)
            warn(service, "creative", release, once=True)
            # Every reconnect reports it again.
            warn(service, "survival", release, once=False)
        self.assertEqual(2, len(logs.output))
        self.assertIn("https://example.org/p.jar", logs.output[0])


if __name__ == "__main__":
    unittest.main()


class ReadLimitedTest(unittest.IsolatedAsyncioTestCase):
    async def test_reads_whole_body_across_chunks_and_enforces_limit(self) -> None:
        from aiohttp import web
        from app.network import read_limited
        body = bytes(range(256)) * 2000  # 512 KB, many chunks

        async def handler(request):
            response = web.StreamResponse()
            await response.prepare(request)
            for start in range(0, len(body), 1000):
                await response.write(body[start:start + 1000])
                await asyncio.sleep(0)
            await response.write_eof()
            return response

        app = web.Application()
        app.router.add_get("/", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/") as response:
                    self.assertEqual(body, await read_limited(response, len(body)))
                async with session.get(f"http://127.0.0.1:{port}/") as response:
                    self.assertIsNone(await read_limited(response, len(body) - 1))
        finally:
            await runner.cleanup()
