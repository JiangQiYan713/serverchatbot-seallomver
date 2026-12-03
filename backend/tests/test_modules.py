import json
import sqlite3
import tempfile
import textwrap
import unittest
from unittest import mock
import zipfile
from pathlib import Path
from types import SimpleNamespace

from nio import MatrixRoom, RoomSendResponse

from app.config import Settings
from app.database import Database
from app.layout import Layout
from app.migrate import migrate, split_config
from app.selfupdate import install
from tests.support import MODULES_SRC, ServiceProxy, build_core, module


def settings(root: Path, **changes) -> Settings:
    values = dict(
        matrix_url="https://matrix.example.org",
        matrix_id="@bot:example.org",
        matrix_password="password",
        room_id="!room:example.org",
        ws_host="127.0.0.1",
        ws_port=8766,
        database_path=root / "bridge.db",
        max_matrix_message_length=256,
        bind_token_ttl_seconds=600,
        unbound_reminder_cooldown_seconds=300,
        matrix_relay_group="main",
        binding_mode="scoped",
        admin_power_level=50,
        avatar_enabled=False,
        update_check_enabled=False,
    )
    values.update(changes)
    return Settings(**values)


class FakeMatrixClient:
    def __init__(self) -> None:
        self.sent = []

    async def room_send(self, **kwargs):
        self.sent.append(kwargs)
        return RoomSendResponse("$event", kwargs["room_id"])


class FakeWebSocket:
    def __init__(self) -> None:
        self.sent = []

    async def send(self, message: str) -> None:
        self.sent.append(json.loads(message))


def write_module(folder: Path, name: str, package: str, body: str, version: str = "1") -> None:
    (folder / package).mkdir(parents=True)
    (folder / "module.yml").write_text(
        f"name: {name}\nversion: '{version}'\napi: 1\npackage: {package}\n", encoding="utf-8"
    )
    (folder / package / "__init__.py").write_text(textwrap.dedent(body), encoding="utf-8")


PLAIN_MODULE = """
from app.modapi import BridgeModule

class M(BridgeModule):
    pass

def setup(context):
    module = M(context)
    {registrations}
    return module

async def handler(request):
    pass
"""


class ModuleLoaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.modules = self.root / "module"
        self.modules.mkdir()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def core(self):
        return build_core(settings(self.root), self.root, self.modules)

    def add(self, folder: str, name: str, registrations: str) -> None:
        write_module(
            self.modules / folder, name, f"pkg_{folder}",
            PLAIN_MODULE.format(registrations=registrations),
        )

    def test_empty_module_dir_is_shell_only(self) -> None:
        core = self.core()
        self.assertEqual([], core.modules)
        self.assertEqual({}, core.ws_routes)
        self.assertEqual({}, core.commands)
        core.database.close()

    def test_conflicting_module_is_refused_as_a_whole(self) -> None:
        self.add("a", "first", "context.command('hello', handler, aliases=['hi'])")
        # Clashes with module "first" (#hi) and with the shell (#admin).
        self.add("b", "second", "context.command('other', handler); context.command('hi', handler)")
        self.add("c", "third", "context.command('admin', handler)")
        self.add("d", "fourth", "context.console_command('status', handler)")
        core = self.core()
        self.assertEqual(["first"], [m.source.name for m in core.modules])
        self.assertNotIn("other", core.commands)  # nothing half-registered
        problems = "\n".join(core.module_problems)
        self.assertIn("#hi 已由模块 first 注册", problems)
        self.assertIn("#admin 是外壳命令", problems)
        self.assertIn("控制台命令 status 与外壳命令 status 冲突", problems)
        core.database.close()

    def test_zip_module_is_loaded_and_reloaded_with_new_code(self) -> None:
        source = self.root / "src"
        write_module(source, "zipped", "pkg_zipped", """
            from app.modapi import BridgeModule
            VALUE = 1
            def setup(context):
                return BridgeModule(context)
        """)

        def pack(value: int) -> None:
            (source / "pkg_zipped" / "__init__.py").write_text(
                "from app.modapi import BridgeModule\n"
                f"VALUE = {value}\n"
                "def setup(context):\n    return BridgeModule(context)\n",
                encoding="utf-8",
            )
            with zipfile.ZipFile(self.modules / "module_zipped.zip", "w") as archive:
                for path in source.rglob("*"):
                    if path.is_file():
                        archive.write(path, path.relative_to(source).as_posix())

        import sys
        pack(1)
        core = self.core()
        self.assertEqual(1, sys.modules["pkg_zipped"].VALUE)
        core.database.close()
        pack(2)
        core = self.core()
        self.assertEqual(2, sys.modules["pkg_zipped"].VALUE)
        core.database.close()

    def test_unsafe_zip_is_rejected(self) -> None:
        with zipfile.ZipFile(self.modules / "evil.zip", "w") as archive:
            archive.writestr("../escape.py", "x")
        core = self.core()
        self.assertIn("不安全", "\n".join(core.module_problems))
        self.assertFalse((self.root / "escape.py").exists())
        core.database.close()

    def test_bundled_modules_load_together(self) -> None:
        core = build_core(settings(self.root), self.root)
        names = [m.source.name for m in core.modules]
        # MCserver before game (game declares after: [MCserver]).
        self.assertLess(names.index("MCserver"), names.index("game"))
        self.assertIn("demo", names)
        self.assertNotIn("demo", core.commands)  # demo is disabled by default
        self.assertEqual({"/minecraft"}, set(core.ws_routes))
        self.assertEqual([], core.module_problems)
        core.database.close()


class GameWithoutMinecraftTest(unittest.IsolatedAsyncioTestCase):
    async def test_game_works_in_matrix_alone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modules = root / "module"
            modules.mkdir()
            import shutil
            shutil.copytree(MODULES_SRC / "game", modules / "game")
            core = build_core(settings(root), root, modules)
            core.matrix_client = FakeMatrixClient()
            await core._start_modules()
            room = MatrixRoom("!room:example.org", "@bot:example.org")
            event = SimpleNamespace(
                sender="@alice:example.org", event_id="$roll", body="#game roll",
                source={"content": {}},
            )
            await core._on_matrix_text(room, event)
            self.assertIn("掷出了", core.matrix_client.sent[-1]["content"]["body"])
            await core._stop_modules()
            core.database.close()


class BindingProtocolTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.service = ServiceProxy(build_core(settings(Path(self.directory.name)), Path(self.directory.name)))
        self.service.matrix_client = FakeMatrixClient()
        self.mc = self.service.mc
        self.mc.database.save_server("vanilla", "原版服", "hash", "main")
        self.socket = FakeWebSocket()
        self.mc.servers = {"vanilla": self.socket}

    def tearDown(self) -> None:
        self.mc.database.close()
        self.service.core.database.close()
        self.directory.cleanup()

    async def test_second_account_cannot_take_a_bound_player(self) -> None:
        self.mc.database.save_binding("@alice:example.org", "vanilla", "Steve", None, "scoped")
        await self.mc._create_bind_token("@bob:example.org")
        token = next(iter(self.mc.bind_tokens))
        await self.mc._confirm_binding(self.socket, "vanilla", {
            "token": token, "playerId": "Steve", "playerUuid": "",
        })
        result = self.socket.sent[-1]
        self.assertEqual("bind_result", result["type"])
        self.assertFalse(result["payload"]["success"])
        self.assertIn("/matrixunbind confirm", result["payload"]["message"])
        self.assertEqual(
            "@alice:example.org", self.mc.database.get_binding_by_player("Steve", "vanilla").matrix_id
        )

    async def test_one_account_binds_two_players(self) -> None:
        for name in ("Steve", "Alex"):
            await self.mc._create_bind_token("@alice:example.org")
            token = list(self.mc.bind_tokens)[-1]
            await self.mc._confirm_binding(self.socket, "vanilla", {
                "token": token, "playerId": name, "playerUuid": "",
            })
        self.assertEqual(2, len(self.mc.database.get_bindings_by_matrix("@alice:example.org")))
        notice = self.service.matrix_client.sent[-2]["content"]["body"]
        self.assertIn("当前已绑定 vanilla:Steve", notice)
        # Plugins get the new binding for %matrixbridge_bind_id%.
        updates = [m for m in self.socket.sent if m["type"] == "binding_info"]
        self.assertEqual("Alex", updates[-1]["payload"]["bindings"][0]["playerId"])

    async def test_unbind_admin_bind_and_query(self) -> None:
        self.mc.database.save_binding("@alice:example.org", "vanilla", "Steve", None, "scoped")
        await self.mc._handle_admin_bind_request(self.socket, "vanilla", {
            "matrixId": "@bob:example.org", "playerId": "Steve", "actor": "Console",
        }, "req-1")
        result = next(m for m in self.socket.sent if m["type"] == "admin_bind_result")
        self.assertTrue(result["payload"]["success"])
        self.assertIn("原绑定 @alice:example.org 已解除", result["payload"]["message"])

        await self.mc._answer_binding_query(self.socket, "vanilla", {"players": ["steve", "Nobody"]}, "q")
        info = self.socket.sent[-1]
        self.assertEqual("q", info["payload"]["requestId"])
        self.assertEqual(
            [{"playerId": "steve", "matrixId": "@bob:example.org"},
             {"playerId": "Nobody", "matrixId": ""}],
            info["payload"]["bindings"],
        )

        await self.mc._handle_unbind_request(self.socket, "vanilla", {
            "playerId": "Steve", "playerUuid": "",
        }, "req-2", admin=False)
        result = next(m for m in self.socket.sent if m["type"] == "unbind_result")
        self.assertTrue(result["payload"]["success"])
        self.assertIsNone(self.mc.database.get_binding_by_player("Steve", "vanilla"))
        await self.mc._handle_unbind_request(self.socket, "vanilla", {"playerId": "Steve"}, "req-3", admin=False)
        self.assertFalse(self.socket.sent[-1]["payload"]["success"])

    async def test_admin_bind_rejects_bad_ids(self) -> None:
        await self.mc._handle_admin_bind_request(self.socket, "vanilla", {
            "matrixId": "bob", "playerId": "Steve",
        }, "req")
        self.assertFalse(self.socket.sent[-1]["payload"]["success"])
        self.assertIsNone(self.mc.database.get_binding_by_player("Steve", "vanilla"))


LEGACY_CONFIG = """
matrix:
  homeserver: "https://matrix.example.org"
  user_id: "@bot:example.org"
  password: "secret"
  room_id: "!room:example.org"
  relay_group: "main"
  admin_power_level: 50
  max_message_length: 300
  rooms:
    death: "!deaths:example.org"
websocket: {host: "127.0.0.1", port: 8770}
storage: {database: "data/bridge.db"}
binding: {mode: "scoped"}
health: {grace_seconds: 90}
avatar: {enabled: false, directory: "data/avatars"}
network: {route_selection: {enabled: false}}
update_check: {enabled: false}
"""


class MigrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "config.yml").write_text(LEGACY_CONFIG, encoding="utf-8")
        data = self.root / "data"
        (data / "avatars").mkdir(parents=True)
        (data / "avatars" / "abc.png").write_bytes(b"png")
        (data / "game").mkdir()
        (data / "game" / "state.json").write_text("{}")
        database = Database(data / "bridge.db")
        database.set_setting("matrix_access_token", "tok")
        database.set_setting("avatar_display_mode", "emote")
        database.set_matrix_admin("@owner:example.org", "owner", "console", "e1")
        database.save_server("vanilla", "原版服", "hash", "main")
        database.save_binding("@alice:example.org", "vanilla", "Steve", None, "scoped")
        database.save_player_avatar(
            "Steve", None, "abc", str(data / "avatars" / "abc.png"), "mxc://x/y"
        )
        database.mark_processed("matrix", "$m")
        database.mark_processed("minecraft", "mc1")
        database.close()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_split_config_keeps_every_value(self) -> None:
        import yaml
        console, module_config, notes = split_config(yaml.safe_load(LEGACY_CONFIG), self.root)
        self.assertEqual("secret", console["matrix"]["password"])
        self.assertEqual(8770, console["websocket"]["port"])
        self.assertNotIn("rooms", console["matrix"])
        self.assertEqual("!deaths:example.org", module_config["matrix"]["rooms"]["death"])
        self.assertEqual(300, module_config["matrix"]["max_message_length"])
        self.assertEqual(90, module_config["health"]["grace_seconds"])
        self.assertEqual("avatar", module_config["avatar"]["directory"])
        self.assertTrue(any("storage" in note for note in notes))

    def test_migration_splits_config_and_data_and_backs_up(self) -> None:
        layout = Layout.detect(self.root)
        self.assertFalse(layout.split)
        lines = migrate(layout)
        self.assertIn("备份", lines[0])
        self.assertFalse((self.root / "config.yml").exists())
        self.assertFalse((self.root / "data").exists())
        backups = list((self.root / ".update").glob("migrate-*"))
        self.assertTrue((backups[0] / "config.yml").is_file())
        self.assertTrue((backups[0] / "data" / "bridge.db").is_file())

        layout = Layout.detect(self.root)
        self.assertTrue(layout.split)
        dac = self.root / "DataAndConfig"
        console = Database(dac / "data_console" / "bridge.db")
        self.assertEqual("tok", console.get_setting("matrix_access_token"))
        self.assertIsNone(console.get_setting("avatar_display_mode"))
        self.assertEqual("owner", console.get_matrix_admin("@owner:example.org").role)
        self.assertEqual([], console.all_servers())
        self.assertTrue(console.is_processed("matrix", "$m"))
        self.assertFalse(console.is_processed("minecraft", "mc1"))
        console.close()
        minecraft = Database(dac / "data_MCserver" / "mcid_bind.db")
        self.assertIsNone(minecraft.get_setting("matrix_access_token"))
        self.assertEqual("emote", minecraft.get_setting("avatar_display_mode"))
        self.assertIsNone(minecraft.get_matrix_admin("@owner:example.org"))
        self.assertEqual("@alice:example.org", minecraft.get_binding_by_player("Steve", "vanilla").matrix_id)
        avatar = minecraft.get_player_avatar("Steve")
        self.assertEqual(dac / "data_MCserver" / "avatar" / "abc.png", Path(avatar.local_path))
        self.assertTrue(Path(avatar.local_path).is_file())
        minecraft.close()
        self.assertTrue((dac / "data_game" / "state.json").is_file())

        # The shell and the MC module read the split files.
        from app.__main__ import load_settings
        shell_settings, raw = load_settings(layout)
        self.assertEqual(8770, shell_settings.ws_port)
        import os
        os.environ["MATRIX_BRIDGE_MODULE_DIR"] = str(MODULES_SRC)
        try:
            from app.core import BotCore
            core = BotCore(shell_settings, layout, console_raw=raw)
            core.load_modules()
        finally:
            os.environ.pop("MATRIX_BRIDGE_MODULE_DIR")
        mc = module(core, "MCserver")
        self.assertEqual(300, mc.settings.max_matrix_message_length)
        self.assertEqual(90, mc.settings.server_health_grace_seconds)
        self.assertEqual(dac / "data_MCserver" / "mcid_bind.db", mc.settings.database_path)
        self.assertTrue((dac / "config_game.yml").is_file())  # created from the example
        mc.database.close()
        core.database.close()

    @unittest.skipUnless(Path("/proc/self/fd").is_dir(), "needs /proc")
    def test_migration_leaves_no_database_handle_open(self) -> None:
        # Windows cannot move an open file (WinError 32), so every sqlite
        # handle on data/bridge.db must be closed before data/ is moved.
        import os
        import app.migrate as migrate_module

        seen: list[list[str]] = []
        real_rename = migrate_module._rename

        def rename(source: Path, destination: Path) -> None:
            fds = Path("/proc/self/fd")
            seen.append([
                os.readlink(fds / fd) for fd in os.listdir(fds)
                if (fds / fd).exists() and "bridge.db" in os.readlink(fds / fd)
            ])
            real_rename(source, destination)

        with mock.patch.object(migrate_module, "_rename", rename):
            migrate(Layout.detect(self.root))
        self.assertTrue(seen)
        self.assertEqual([[]] * len(seen), seen)

    def test_locked_data_rolls_back_without_touching_files(self) -> None:
        import app.migrate as migrate_module
        from app.migrate import MigrationError

        before = sorted(p.relative_to(self.root / "data") for p in (self.root / "data").rglob("*"))
        real_rename = Path.rename

        def rename(path: Path, target: Path) -> Path:
            if path.name == "data":
                raise PermissionError(32, "另一个程序正在使用此文件")
            return real_rename(path, target)

        with mock.patch.object(Path, "rename", rename), mock.patch.object(migrate_module.time, "sleep"):
            with self.assertRaises(MigrationError):
                migrate(Layout.detect(self.root))
        after = sorted(p.relative_to(self.root / "data") for p in (self.root / "data").rglob("*"))
        self.assertEqual(before, after)
        self.assertTrue((self.root / "config.yml").is_file())
        self.assertFalse((self.root / "DataAndConfig").exists())
        self.assertFalse((self.root / "DataAndConfig.migrating").exists())

    def test_failed_migration_leaves_old_layout(self) -> None:
        (self.root / "DataAndConfig").mkdir()
        (self.root / "DataAndConfig" / "something").write_text("x")
        from app.migrate import MigrationError
        with self.assertRaises(MigrationError):
            migrate(Layout.detect(self.root))
        self.assertTrue((self.root / "config.yml").is_file())
        self.assertTrue((self.root / "data" / "bridge.db").is_file())
        self.assertFalse((self.root / "DataAndConfig.migrating").exists())


class FirstRunTest(unittest.TestCase):
    def test_fresh_install_writes_console_config(self) -> None:
        from app.__main__ import create_first_config
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config_console.example.yml").write_text("matrix: {}\n")
            layout = Layout.detect(root)
            self.assertTrue(create_first_config(layout))
            self.assertTrue(Layout.detect(root).split)
            self.assertFalse(create_first_config(Layout.detect(root)))


class ModuleUpdateTest(unittest.TestCase):
    def files(self) -> dict[str, bytes]:
        return {
            "app/__init__.py": b'__version__ = "1.0.0"\n',
            "app/__main__.py": b"",
            "requirements.txt": b"",
            "module/module_MCserver.zip": b"mc",
            "module/module_game.zip": b"game",
        }

    def test_first_update_installs_modules_later_removed_stay_removed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "app").mkdir()
            install(root, self.files(), "0.5.0")
            self.assertTrue((root / "module" / "module_game.zip").is_file())
            (root / "module" / "module_game.zip").unlink()
            result = install(root, {**self.files(), "module/module_MCserver.zip": b"mc2"}, "1.0.0")
            self.assertEqual(b"mc2", (root / "module" / "module_MCserver.zip").read_bytes())
            self.assertFalse((root / "module" / "module_game.zip").exists())
            self.assertEqual(["module/module_game.zip"], result.skipped_modules)


if __name__ == "__main__":
    unittest.main()
