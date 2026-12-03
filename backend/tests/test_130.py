"""1.3.0: plugin settings pushed by the backend, multi-server website,
data exports, file sharing, password changes and the sensitive-operation log."""
import tempfile
import unittest
from pathlib import Path

from tests.support import build_service  # noqa: F401  (adds modules_src to sys.path)
from tests.test_alpha110 import settings
from tests.test_service import FakeMatrixClient, FakeWebSocket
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
