"""1.1.0: unbound-player bridging scope, plugin requests, module config upgrade."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import yaml

from app.config import Settings
from app.config.upgrade import section_block, update_module_config
from tests.support import build_service  # noqa: F401  (adds modules_src to sys.path)
from tests.test_mcserver_service import FakeMatrixClient, FakeWebSocket
from module_mcserver.connection.protocol import encode, make_envelope


def settings(root: Path, **overrides) -> Settings:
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
        module_update_check_enabled=False,
    )
    values.update(overrides)
    return Settings(**values)


class UnboundScopeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.service = build_service(settings(root), root)
        self.matrix = FakeMatrixClient()
        self.service.matrix_client = self.matrix
        self.service.database.save_server("vanilla", "原版服", "hash-a", "main")
        self.service.database.save_server("survival", "生存服", "hash-b", "main")
        self.vanilla = FakeWebSocket()
        self.survival = FakeWebSocket()
        self.service.servers = {"vanilla": self.vanilla, "survival": self.survival}
        self.service.connection_token_hashes = {"vanilla": "hash-a", "survival": "hash-b"}

    def tearDown(self) -> None:
        self.service.database.close()
        self.directory.cleanup()

    async def chat(self, player: str, text: str = "hello", message_id: str = "m1") -> None:
        envelope = make_envelope("player_chat", {
            "playerName": player, "playerUuid": "u", "message": {"plain": text},
        }, "vanilla", message_id)
        await self.service._process_minecraft_message(self.vanilla, encode(envelope), "vanilla")

    async def test_defaults_do_not_bridge_unbound_players(self) -> None:
        self.assertFalse(self.service.settings.unbound_send_chat)
        self.assertFalse(self.service.settings.unbound_receive_messages)
        await self.chat("Alex")
        self.assertEqual([], self.matrix.sent)
        self.assertEqual([], self.survival.sent)  # no cross-server relay either
        # Still acknowledged, so the plugin does not resend it.
        self.assertEqual(["ack"], [m["type"] for m in self.vanilla.sent])

    async def test_bound_players_are_bridged(self) -> None:
        self.service.database.save_binding("@alice:example.org", "vanilla", "Steve", "u", "scoped")
        await self.chat("steve")  # names are case-insensitive
        self.assertEqual(1, len(self.matrix.sent))
        self.assertEqual("relay_message", self.survival.sent[0]["type"])

    async def test_unbound_game_commands_are_not_run(self) -> None:
        await self.chat("Alex", "#game dice")
        self.assertEqual([], self.matrix.sent)

    async def test_policy_is_sent_after_hello_to_new_plugins_only(self) -> None:
        old = make_envelope("hello", {"serverName": "原版服", "pluginVersion": "1.0.0"}, "vanilla")
        await self.service._process_minecraft_message(self.vanilla, encode(old), "vanilla")
        self.assertNotIn("bridge_policy", [m["type"] for m in self.vanilla.sent])
        new = make_envelope("hello", {
            "serverName": "原版服", "pluginVersion": "1.1.0",
            "features": ["bridge_policy", "module_request"],
            "integrations": {"AuthMe": "5.6.0", "dynmap": None},
        }, "vanilla")
        await self.service._process_minecraft_message(self.vanilla, encode(new), "vanilla")
        policy = [m for m in self.vanilla.sent if m["type"] == "bridge_policy"][0]
        self.assertEqual(
            {"sendChat": False, "receiveMessages": False}, policy["payload"]["unboundPlayers"]
        )
        info = {s["serverId"]: s for s in self.service.api.servers()}
        self.assertEqual("5.6.0", info["vanilla"]["integrations"]["AuthMe"])
        self.assertIn("module_request", info["vanilla"]["features"])

    async def test_plugin_request_round_trip_and_errors(self) -> None:
        self.service.server_hello["vanilla"] = {"features": ["module_request"]}

        async def answer() -> None:
            while not self.vanilla.sent:
                await asyncio.sleep(0)
            request = self.vanilla.sent[-1]
            self.assertEqual("module_request", request["type"])
            # A different server cannot answer it.
            reply = make_envelope("module_response", {
                "requestId": request["payload"]["requestId"], "ok": True, "data": {"x": 0},
            }, "survival")
            await self.service._process_minecraft_message(self.survival, encode(reply), "survival")
            reply = make_envelope("module_response", {
                "requestId": request["payload"]["requestId"], "ok": True, "data": {"x": 1},
            }, "vanilla")
            await self.service._process_minecraft_message(self.vanilla, encode(reply), "vanilla")

        responder = asyncio.create_task(answer())
        result = await self.service.api.request("vanilla", "web.overview", {}, timeout=2)
        await responder
        self.assertEqual({"x": 1}, result)
        with self.assertRaises(self.service.api.RequestError):
            await self.service.api.request("survival", "web.overview", {}, timeout=1)  # old plugin
        with self.assertRaises(self.service.api.RequestError):
            await self.service.api.request("vanilla", "web.overview", {}, timeout=0.05)  # timeout
        self.assertEqual({}, self.service.plugin_requests)


class ModuleConfigUpdateTest(unittest.TestCase):
    EXAMPLE = (
        "# header\n\nconfig_version: 2\n\n"
        "# 未绑定玩家\nunbound_players:\n  # 聊天\n  send_chat: false\n  receive_messages: false\n\n"
        "binding:\n  mode: scoped\n  token_ttl_seconds: 600\n"
    )

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.example = self.root / "config_X.example.yml"
        self.example.write_text(self.EXAMPLE, encoding="utf-8")
        self.config = self.root / "DataAndConfig" / "config_X.yml"
        self.config.parent.mkdir()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_missing_sections_are_appended_with_comments_and_backup(self) -> None:
        original = "# 我的注释\nbinding:\n  mode: online_uuid\n  token_ttl_seconds: 60\n"
        self.config.write_text(original, encoding="utf-8")
        added = update_module_config(self.config, self.example, self.config.parent)
        self.assertEqual(["unbound_players"], added)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("# 我的注释", text)
        self.assertIn("# 未绑定玩家\nunbound_players:\n  # 聊天", text)
        data = yaml.safe_load(text)
        self.assertEqual(2, data["config_version"])
        self.assertEqual("online_uuid", data["binding"]["mode"])
        self.assertFalse(data["unbound_players"]["send_chat"])
        backups = list((self.config.parent / "config-backups").iterdir())
        self.assertEqual(original, backups[0].read_text(encoding="utf-8"))
        # Up to date now: nothing happens the second time.
        self.assertEqual([], update_module_config(self.config, self.example, self.config.parent))

    def test_missing_nested_key_rewrites_merged_config(self) -> None:
        self.config.write_text("binding:\n  mode: online_uuid\n", encoding="utf-8")
        added = update_module_config(self.config, self.example, self.config.parent)
        self.assertIn("binding.token_ttl_seconds", added)
        data = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual("online_uuid", data["binding"]["mode"])
        self.assertEqual(600, data["binding"]["token_ttl_seconds"])
        self.assertEqual(2, data["config_version"])

    def test_section_block(self) -> None:
        self.assertEqual(
            "binding:\n  mode: scoped\n  token_ttl_seconds: 600",
            section_block(self.EXAMPLE, "binding"),
        )
        self.assertIsNone(section_block(self.EXAMPLE, "nothing"))

    def test_real_mcserver_example_upgrades_a_migrated_config(self) -> None:
        from tests.support import MODULES_SRC
        example = MODULES_SRC / "MCserver" / "config_MCserver.example.yml"
        self.config.write_text("matrix:\n  max_message_length: 300\n", encoding="utf-8")
        update_module_config(self.config, example, self.config.parent)
        data = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual(300, data["matrix"]["max_message_length"])
        self.assertEqual({"send_chat": False, "receive_messages": False, "send_join_quit": False, "send_death": False, "send_advancement": False}, data["unbound_players"])


if __name__ == "__main__":
    unittest.main()
