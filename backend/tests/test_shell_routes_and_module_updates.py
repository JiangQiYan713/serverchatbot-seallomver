"""1.2.0: three-target route choice, GitHub rate-limit fallback, per-module
releases (check / update / install), min_shell, nested config upgrades,
unbound join/death/advancement scope, item icons from resource packs."""
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import yaml
from aiohttp import web

from app import __version__
from app.config import parse_duration
from app.config.upgrade import update_module_config
from app.modules.loader import discover
from app.updates.modules import ModuleUpdateError, ModuleUpdater, installed_modules, min_shell_from_notes
from app.network import RetryOtherRoute, RouteMonitor, RouteResult, RouteSessions, validate_probe_targets
from app.updates import fetch_github_json
from tests.support import build_service  # noqa: F401  (adds modules_src to sys.path)
from tests.test_mcserver_unbound_scope import settings
from tests.test_mcserver_service import FakeMatrixClient, FakeWebSocket
from module_mcserver.connection.protocol import encode, make_envelope

BACKEND = Path(__file__).resolve().parent.parent


def monitor(**overrides) -> RouteMonitor:
    options = dict(
        interval_seconds=60, probe_timeout_seconds=2, switch_margin_ms=50, include_direct=True,
        scan_host="127.0.0.1", ports=(), extra_proxies=(), log_each_scan=False,
        probe_targets={"GitHub": "https://github.com/robots.txt", "Cloudflare": "https://cf/trace"},
    )
    options.update(overrides)
    return RouteMonitor("https://matrix.example.org", **options)


def route(proxy, matrix, github, cloudflare) -> RouteResult:
    return RouteResult(proxy, matrix, "" if matrix else "超时",
                       (("GitHub", github), ("Cloudflare", cloudflare)))


class RouteChoiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_routes_reaching_all_three_targets_win_then_lowest_latency(self) -> None:
        m = monitor()
        fast_partial = route("socks5://127.0.0.1:1", 20, None, 30)     # GitHub blocked
        slow_full = route("socks5://127.0.0.1:2", 200, 300, 250)
        faster_full = route("http://127.0.0.1:3", 150, 120, 90)
        no_matrix = route("socks5://127.0.0.1:4", None, 10, 10)
        await m._choose([fast_partial, slow_full, faster_full, no_matrix])
        self.assertEqual("http://127.0.0.1:3", m.current)
        # Equal reach, small gain: stay. Better reach: always switch.
        await m._choose([route("http://127.0.0.1:3", 160, 130, 95), route("socks5://x:5", 150, 120, 90)])
        self.assertEqual("http://127.0.0.1:3", m.current)
        await m._choose([route("http://127.0.0.1:3", 100, None, 50), route("socks5://x:5", 900, 900, 900)])
        self.assertEqual("socks5://x:5", m.current)
        # A route that cannot reach Matrix is never chosen.
        await m._choose([no_matrix])
        self.assertEqual("socks5://x:5", m.current)

    async def test_candidates_include_routes_that_only_reach_github(self) -> None:
        m = monitor()
        m.current = None
        m.results = [route(None, 50, None, None), route("socks5://p:1", None, 80, 80)]
        self.assertEqual([None, "socks5://p:1"], m.candidates())

    async def test_measure_route_probes_every_target(self) -> None:
        hits = []

        async def handler(request):
            hits.append(request.path)
            return web.Response(text="ok")

        app = web.Application()
        app.router.add_get("/{tail:.*}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        m = monitor(probe_targets={"GitHub": f"http://127.0.0.1:{port}/gh", "Cloudflare": "http://127.0.0.1:1/x"})
        m.probe_url = f"http://127.0.0.1:{port}/_matrix/client/versions"
        result = await m._measure_route(None)
        await runner.cleanup()
        self.assertTrue(result.ok)
        self.assertEqual((2, 3), (result.reachable, result.total))
        self.assertIn("/gh", hits)
        self.assertIn("Cloudflare ✗", result.describe_targets())

    def test_probe_target_config(self) -> None:
        self.assertIn("GitHub", validate_probe_targets(None))
        self.assertEqual({"A": "https://a.example"}, validate_probe_targets({"A": "https://a.example", "B": ""}))
        with self.assertRaises(ValueError):
            validate_probe_targets({"A": "ftp://x"})

    def test_durations(self) -> None:
        self.assertEqual((86400, 1800, 21600, 120), tuple(parse_duration(v, "x") for v in ("1d", "30m", "6h", 120)))
        for bad in ("1w", "10s", True, "-1d"):
            with self.assertRaises(ValueError):
                parse_duration(bad, "x")


class FakeSession:
    def __init__(self, proxy, log):
        self.proxy, self.log = proxy, log


class RateLimitFallbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_route_sessions_try_the_next_route_on_retry_other_route(self) -> None:
        tried = []

        class Monitor:
            def candidates(self):
                return ["socks5://a:1", None]

        sessions = RouteSessions(Monitor(), timeout_seconds=5, user_agent="t")

        async def action(session):
            tried.append(session)
            if len(tried) == 1:
                raise RetryOtherRoute("403")
            return "ok"

        self.assertEqual("ok", await sessions.request(action))
        self.assertEqual(2, len(tried))
        await sessions.close()

    async def test_github_403_falls_through_to_another_route(self) -> None:
        calls = []

        class Response:
            def __init__(self, status):
                self.status = status
                self.headers = {"X-RateLimit-Reset": "1700000000"}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def json(self):
                return [{"tag_name": "v9.9.9"}]

        class Session:
            def __init__(self, status):
                self.status = status

            def get(self, url, **kwargs):
                calls.append(self.status)
                return Response(self.status)

        class Routes:
            async def request(self, action):
                for status in (403, 200):
                    try:
                        return await action(Session(status))
                    except RetryOtherRoute:
                        continue
                raise AssertionError("no route left")

        data = await fetch_github_json("https://api.github.com/x", Routes())
        self.assertEqual([403, 200], calls)
        self.assertEqual("v9.9.9", data[0]["tag_name"])


def module_zip(name: str, version: str, min_shell: str = "", wrap: bool = False, split=None) -> bytes:
    buffer = io.BytesIO()
    prefix = f"{name}/" if wrap else ""
    manifest = {"name": name, "version": version, "api": 1, "package": f"module_{name.lower()}"}
    if split:
        manifest["split"] = split
    if min_shell:
        manifest["min_shell"] = min_shell
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(prefix + "module.yml", yaml.safe_dump(manifest))
        archive.writestr(prefix + f"module_{name.lower()}/__init__.py", "")
    return buffer.getvalue()


def release(name: str, version: str, data: bytes, notes: str = "", prerelease: bool = True) -> dict:
    return {
        "tag_name": f"module-{name}-v{version}", "html_url": f"https://gh/{name}/{version}",
        "prerelease": prerelease, "body": notes,
        "assets": [{"name": f"module_{name}.zip", "browser_download_url": f"https://dl/{name}/{version}",
                    "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest()}],
    }


class ModuleReleaseTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.module_dir = Path(self.directory.name) / "module"
        self.module_dir.mkdir()
        self.downloads: dict[str, bytes] = {}
        self.releases: list[dict] = []
        self.updater = ModuleUpdater("o/r", True, object(), self.module_dir, "1.2.0-alpha.1")

        async def fake_fetch(url, sessions):
            return self.releases if "page=1" in url else []

        async def fake_download(asset):
            return self.downloads[asset.url]

        import app.updates.modules as modupdate
        self._original = modupdate.fetch_github_json
        modupdate.fetch_github_json = fake_fetch
        self.updater._download = fake_download

    def tearDown(self) -> None:
        import app.updates.modules as modupdate
        modupdate.fetch_github_json = self._original
        self.directory.cleanup()

    def publish(self, name, version, notes="通过测试的最早外壳版本：1.2.0-alpha.1", min_shell=""):
        data = module_zip(name, version, min_shell)
        self.downloads[f"https://dl/{name}/{version}"] = data
        self.releases.append(release(name, version, data, notes))
        return data

    async def test_split_modules_come_along(self) -> None:
        """2.12.0-beta.14: updating from before a split also installs the modules the features moved to."""
        split = {"before": "2.12.0-beta.1", "modules": ["birthday", "perf", "missing"]}
        (self.module_dir / "module_MCwebsite.zip").write_bytes(module_zip("MCwebsite", "2.11.0-beta.12"))
        (self.module_dir / "module_perf.zip").write_bytes(module_zip("perf", "1.0.0-beta.1"))   # already there
        data = module_zip("MCwebsite", "2.12.0-beta.1", split=split)
        self.downloads["https://dl/MCwebsite/2.12.0-beta.1"] = data
        self.releases.append(release("MCwebsite", "2.12.0-beta.1", data, "通过测试的最早外壳版本：1.2.0-alpha.1"))
        self.publish("birthday", "1.0.0-beta.1")
        self.publish("perf", "1.0.0-beta.2")
        self.assertEqual(("MCwebsite", "2.11.0-beta.12", "2.12.0-beta.1"), await self.updater.install("MCwebsite", allow_new=False))
        self.assertEqual("birthday", self.updater.last_split[0][0])
        self.assertEqual(("missing", ""), self.updater.last_split[1][:2])                # no release: a warning only
        self.assertEqual(2, len(self.updater.last_split))                                # perf was installed already
        self.assertTrue((self.module_dir / "module_birthday.zip").exists())
        self.assertEqual("1.0.0-beta.1", next(m.version for m in installed_modules(self.module_dir) if m.name == "perf"))
        # from a version after the split: nothing extra
        (self.module_dir / "module_birthday.zip").unlink()
        data = module_zip("MCwebsite", "2.12.0-beta.2", split=split)
        self.downloads["https://dl/MCwebsite/2.12.0-beta.2"] = data
        self.releases.append(release("MCwebsite", "2.12.0-beta.2", data, "通过测试的最早外壳版本：1.2.0-alpha.1"))
        await self.updater.install("MCwebsite", allow_new=False)
        self.assertEqual([], self.updater.last_split)
        self.assertFalse((self.module_dir / "module_birthday.zip").exists())

    async def test_check_update_and_install(self) -> None:
        (self.module_dir / "module_MCserver.zip").write_bytes(module_zip("MCserver", "1.1.0-alpha.1"))
        (self.module_dir / "module_game.zip").write_bytes(module_zip("game", "1.1.0-alpha.1", wrap=True))
        self.publish("MCserver", "1.1.0-alpha.1")
        new = self.publish("MCserver", "1.2.0-alpha.1")
        self.publish("game", "1.1.0-alpha.1")
        self.publish("MCwebsite", "1.2.0-alpha.1")
        self.releases.append({"tag_name": "v1.2.0-alpha.1", "assets": [], "prerelease": True})

        result = await self.updater.check()
        self.assertEqual(["MCserver"], result.updatable)
        text = "\n".join(result.lines)
        self.assertIn("1.1.0-alpha.1 → 1.2.0-alpha.1", text)
        self.assertIn("game 1.1.0-alpha.1：已是最新", text)
        self.assertIn("MCwebsite 1.2.0-alpha.1：未安装", text)

        self.assertEqual(("MCserver", "1.1.0-alpha.1", "1.2.0-alpha.1"),
                         await self.updater.install("mcserver", allow_new=False))
        self.assertEqual(new, (self.module_dir / "module_MCserver.zip").read_bytes())
        backups = list((self.module_dir / ".backup").iterdir())
        self.assertEqual(1, len(backups))
        self.assertIn("1.1.0-alpha.1", backups[0].name)
        # Hidden backups are not loaded as modules.
        self.assertEqual({"MCserver", "game"}, {m.name for m in installed_modules(self.module_dir)})

        with self.assertRaisesRegex(ModuleUpdateError, "module install"):
            await self.updater.install("MCwebsite", allow_new=False)
        await self.updater.install("MCwebsite", allow_new=True)
        self.assertTrue((self.module_dir / "module_MCwebsite.zip").is_file())
        with self.assertRaisesRegex(ModuleUpdateError, "已是最新"):
            await self.updater.install("MCwebsite", allow_new=True)

    async def test_refusals(self) -> None:
        self.publish("future", "2.0.0", notes="通过测试的最早外壳版本：9.0.0")
        with self.assertRaisesRegex(ModuleUpdateError, "需要外壳 9.0.0"):
            await self.updater.install("future", allow_new=True)
        self.publish("sneaky", "1.0.0", notes="", min_shell="9.0.0")
        with self.assertRaisesRegex(ModuleUpdateError, "9.0.0"):
            await self.updater.install("sneaky", allow_new=True)
        self.assertFalse((self.module_dir / "module_sneaky.zip").exists())
        folder = self.module_dir / "devcopy"
        folder.mkdir()
        (folder / "module.yml").write_text("name: dev\nversion: 0.1.0\npackage: module_dev\n")
        self.publish("dev", "0.2.0")
        with self.assertRaisesRegex(ModuleUpdateError, "文件夹"):
            await self.updater.install("dev", allow_new=False)
        self.publish("missing", "1.0.0")
        self.downloads["https://dl/missing/1.0.0"] = module_zip("other", "1.0.0")
        with self.assertRaisesRegex(ModuleUpdateError, "模块名"):
            await self.updater.install("missing", allow_new=True)

    def test_min_shell_notes(self) -> None:
        self.assertEqual("1.2.0-alpha.1", min_shell_from_notes("…\n通过测试的最早外壳版本：v1.2.0-alpha.1（Windows）"))
        self.assertEqual("1.1.0", min_shell_from_notes("Minimum shell: 1.1.0"))
        self.assertEqual("", min_shell_from_notes("nothing"))

    def test_loader_refuses_a_module_needing_a_newer_shell(self) -> None:
        (self.module_dir / "module_future.zip").write_bytes(module_zip("future", "1.0.0", "99.0.0"))
        sources, problems = discover(self.module_dir)
        self.assertEqual([], sources)
        self.assertIn("99.0.0", problems[0])


class RestoreModulesTest(unittest.TestCase):
    def test_upgrades_that_used_modules_get_them_back(self) -> None:
        import os
        from app.console.startup import modules_to_restore
        from app.core.layout import Layout

        os.environ.pop("MATRIX_URL", None)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fresh = Layout(root, False, root / "config.yml")
            self.assertEqual([], modules_to_restore(fresh, []))          # new install
            (root / "config.yml").write_text("matrix: {}\n")
            self.assertEqual(["MCserver", "game"], modules_to_restore(fresh, []))  # from 0.x
            self.assertEqual([], modules_to_restore(fresh, ["MCserver"]))
            (root / "DataAndConfig").mkdir()
            (root / "DataAndConfig" / "config_console.yml").write_text("{}")
            (root / "DataAndConfig" / "config_MCserver.yml").write_text("{}")
            split = Layout(root, True, root / "config.yml")
            self.assertEqual(["MCserver"], modules_to_restore(split, []))


class ConfigUpgradeTest(unittest.TestCase):
    def test_1_1_console_config_gains_new_keys_with_comments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config_console.yml"
            old = (BACKEND / "tests" / "data" / "config_console-1.1.0.yml").read_text(encoding="utf-8")
            config.write_text(old.replace('homeserver: "https://matrix.example.org"',
                                          'homeserver: "https://mine.example"'), encoding="utf-8")
            added = update_module_config(config, BACKEND / "config_console.example.yml", root)
            self.assertIn("network.route_selection.probe_targets", added)
            self.assertIn("module_updates", added)
            text = config.read_text(encoding="utf-8")
            self.assertNotIn("由后台自动升级", text)  # edited in place, not re-dumped
            self.assertIn("# 除 Matrix 服务器外还要测量的目标", text)
            data = yaml.safe_load(text)
            self.assertEqual("https://mine.example", data["matrix"]["homeserver"])
            self.assertEqual(2, data["config_version"])
            self.assertEqual("1d", data["module_updates"]["interval"])
            self.assertIn("GitHub", data["network"]["route_selection"]["probe_targets"])
            self.assertEqual(1, len(list((root / "config-backups").iterdir())))

    def test_mcserver_v2_config_gains_unbound_event_switches(self) -> None:
        example = BACKEND / "modules_src" / "MCserver" / "config_MCserver.example.yml"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "config_MCserver.yml"
            config.write_text(
                "config_version: 2\nunbound_players:\n  # mine\n  send_chat: true\n  receive_messages: false\n",
                encoding="utf-8",
            )
            update_module_config(config, example, root)
            text = config.read_text(encoding="utf-8")
            data = yaml.safe_load(text)
            self.assertTrue(data["unbound_players"]["send_chat"])
            self.assertFalse(data["unbound_players"]["send_death"])
            self.assertIn("# mine", text)
            self.assertIn("# 未绑定玩家的死亡消息", text)


class UnboundEventsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.service.database.close()
        self.directory.cleanup()

    def make(self, **overrides):
        self.service = build_service(settings(self.root, reconnect_guard_enabled=False, **overrides), self.root)
        self.matrix = FakeMatrixClient()
        self.service.matrix_client = self.matrix
        self.service.database.save_server("vanilla", "原版服", "hash-a", "main")
        self.socket = FakeWebSocket()
        self.service.servers = {"vanilla": self.socket}
        self.service.connection_token_hashes = {"vanilla": "hash-a"}

    async def send(self, kind: str, player: str, number: int) -> None:
        payload = {"playerName": player, "playerUuid": "u"}
        if kind in {"player_death", "player_advancement"}:
            payload["message"] = {"plain": f"{player} 发生了 {kind}"}
        envelope = make_envelope(kind, payload, "vanilla", f"m{number}")
        await self.service._process_minecraft_message(self.socket, encode(envelope), "vanilla")

    async def run_events(self) -> list[str]:
        for number, kind in enumerate(("player_join", "player_death", "player_advancement", "player_quit")):
            await self.send(kind, "Alex", number)
        return [item["content"]["body"] for item in self.matrix.sent]

    async def test_unbound_events_are_not_bridged_by_default(self) -> None:
        self.make()
        self.assertEqual([], await self.run_events())
        self.assertEqual(4, sum(1 for m in self.socket.sent if m["type"] == "ack"))

    async def test_each_kind_has_its_own_switch(self) -> None:
        self.make(unbound_send_death=True)
        bodies = await self.run_events()
        self.assertEqual(1, len(bodies))
        self.assertIn("player_death", bodies[0])

    async def test_bound_players_events_are_bridged(self) -> None:
        self.make()
        self.service.database.save_binding("@a:example.org", "vanilla", "Alex", "u", "scoped")
        self.assertEqual(4, len(await self.run_events()))


class IconRendererTest(unittest.TestCase):
    def setUp(self) -> None:
        from PIL import Image

        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.vanilla, self.pack = root / "vanilla", root / "pack"

        from module_mcwebsite.inventory.icons.layers import write_member

        writers: dict[Path, dict] = {}

        def put(base: Path, name: str, data: bytes) -> None:
            base.mkdir(parents=True, exist_ok=True)
            write_member(writers.setdefault(base, {}), base, name, data)

        def texture(base: Path, ns: str, path: str, colour) -> None:
            buffer = io.BytesIO()
            Image.new("RGBA", (16, 16), colour).save(buffer, "PNG")
            put(base, f"assets/{ns}/textures/{path}.png", buffer.getvalue())

        def model(base: Path, ns: str, path: str, data) -> None:
            put(base, f"assets/{ns}/models/{path}.json", json.dumps(data).encode())

        texture(self.vanilla, "minecraft", "item/stick", (255, 0, 0, 255))
        texture(self.vanilla, "minecraft", "block/stone", (128, 128, 128, 255))
        model(self.vanilla, "minecraft", "item/generated", {"parent": "builtin/generated"})
        model(self.vanilla, "minecraft", "item/stick", {"parent": "item/generated", "textures": {"layer0": "item/stick"}})
        model(self.vanilla, "minecraft", "block/cube_all", {
            "elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": {
                f: {"texture": "#all"} for f in ("up", "down", "north", "south", "east", "west")}}]})
        model(self.vanilla, "minecraft", "block/stone", {"parent": "block/cube_all", "textures": {"all": "block/stone"}})
        model(self.vanilla, "minecraft", "item/stone", {"parent": "block/stone"})
        # Server pack: CustomModelData 7 on a stick → a custom wand (pre-1.21.4 overrides)
        model(self.pack, "minecraft", "item/stick", {
            "parent": "item/generated", "textures": {"layer0": "item/stick"},
            "overrides": [{"predicate": {"custom_model_data": 7}, "model": "myplugin:item/wand"}]})
        texture(self.pack, "myplugin", "item/wand", (0, 0, 255, 255))
        model(self.pack, "myplugin", "item/wand", {"parent": "minecraft:item/generated", "textures": {"layer0": "myplugin:item/wand"}})
        # 1.21.4+ item definition with range_dispatch on custom_model_data
        put(self.pack, "assets/minecraft/items/paper.json", json.dumps({"model": {
            "type": "minecraft:range_dispatch", "property": "minecraft:custom_model_data",
            "entries": [{"threshold": 3, "model": {"type": "minecraft:model", "model": "myplugin:item/wand"}}],
            "fallback": {"type": "minecraft:model", "model": "minecraft:item/stick"}}}).encode())
        for segment_writers in writers.values():
            for writer in segment_writers.values():
                writer.close()
        from module_mcwebsite.inventory.icons.layers import AssetLayers
        from module_mcwebsite.inventory.icons.render import IconRenderer

        self.renderer = IconRenderer(AssetLayers([self.pack, self.vanilla]))

    def tearDown(self) -> None:
        self.directory.cleanup()

    def centre(self, data: bytes):
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.convert("RGBA").getpixel((32, 32))

    def test_flat_item_custom_model_data_and_item_definitions(self) -> None:
        self.assertEqual((255, 0, 0, 255), self.centre(self.renderer.render("minecraft:stick")))
        self.assertEqual((0, 0, 255, 255), self.centre(self.renderer.render("minecraft:stick", cmd=7)))
        self.assertEqual((0, 0, 255, 255), self.centre(self.renderer.render("minecraft:paper", cmd=5)))
        self.assertEqual((255, 0, 0, 255), self.centre(self.renderer.render("minecraft:paper", cmd=1)))
        self.assertEqual((0, 0, 255, 255), self.centre(self.renderer.render("minecraft:stone", item_model="myplugin:wand")))

    def test_blocks_render_as_shaded_boxes(self) -> None:
        from PIL import Image

        with Image.open(io.BytesIO(self.renderer.render("minecraft:stone"))) as image:
            image = image.convert("RGBA")
            top, left, right = image.getpixel((32, 16)), image.getpixel((16, 40)), image.getpixel((48, 40))
        self.assertEqual((128, 128, 128, 255), top)
        self.assertGreater(left[0], right[0])  # left face lighter than right
        self.assertIsNone(self.renderer.render("minecraft:unknown_thing"))

    def test_resource_pack_paths_cannot_escape(self) -> None:
        from module_mcwebsite.inventory.icons.layers import extract_assets

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("assets/minecraft/textures/item/ok.png", b"x")
            archive.writestr("assets/minecraft/textures/item/../../../../evil.png", b"x")
            archive.writestr("assets/minecraft/sounds/a.ogg", b"x")
            archive.writestr("pack.mcmeta", b"{}")
        with tempfile.TemporaryDirectory() as directory:
            with zipfile.ZipFile(buffer) as archive:
                count = extract_assets(archive, Path(directory), only_minecraft=False)
            self.assertEqual(1, count)
            self.assertFalse((Path(directory) / "evil.png").exists())
            with zipfile.ZipFile(Path(directory) / "textures.zip") as segment:
                self.assertEqual(["assets/minecraft/textures/item/ok.png"], segment.namelist())


class VersionTest(unittest.TestCase):
    def test_modules_never_need_a_newer_shell_than_this_one(self) -> None:
        from app.updates import is_newer

        for name in ("MCserver", "MCwebsite"):
            manifest = yaml.safe_load((BACKEND / "modules_src" / name / "module.yml").read_text(encoding="utf-8"))
            self.assertFalse(is_newer(manifest["min_shell"], __version__), name)


if __name__ == "__main__":
    unittest.main()
