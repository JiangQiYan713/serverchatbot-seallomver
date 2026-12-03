import asyncio
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.config import Settings
from app.matrix.formatting import matrix_event_html, plugin_html, sanitize_html
from app.matrix.mentions import game_chat_content
from app.util.schedule import QuietWindows
from tests.support import build_service
from nio import RoomSendResponse


class FakeJoinClient:
    def __init__(self) -> None:
        self.sent = []
        self.rooms = {"!main:example.org": object()}
        self.joined = []

    async def join(self, room_id):
        self.joined.append(room_id)
        if room_id == "#chat:example.org":  # homeservers accept aliases in /join
            room_id = "!ok-alias-chat:example.org"
        if room_id.startswith("!ok"):
            self.rooms[room_id] = object()
            return SimpleNamespace(room_id=room_id)
        return SimpleNamespace(message="forbidden")

    async def room_resolve_alias(self, alias):
        known = {"#chat:example.org": "!ok-alias-chat:example.org"}
        if alias in known:
            return SimpleNamespace(room_id=known[alias])
        return SimpleNamespace(message="not found")

    async def room_send(self, **kwargs):
        self.sent.append(kwargs)
        return RoomSendResponse("$event", kwargs["room_id"])


class FormattingTest(unittest.TestCase):
    def test_sanitizer_keeps_only_allowed_markup(self) -> None:
        cleaned = sanitize_html(
            '<b onclick="x">a</b><img src=x><script>bad()</script>'
            '<font color="#00ff00">g</font><a href="javascript:x">l</a>'
        )
        self.assertEqual('<b>a</b><span data-mx-color="#00FF00">g</span>l', cleaned)

    def test_matrix_reply_fallback_removed_and_mentions_renamed(self) -> None:
        event = SimpleNamespace(source={"content": {
            "format": "org.matrix.custom.html",
            "formatted_body": '<mx-reply><blockquote>quoted</blockquote></mx-reply>'
                              '<a href="https://matrix.to/#/@a:x.org">Alice</a> <strong>hi</strong>',
        }})
        self.assertEqual("@Steve <b>hi</b>", matrix_event_html(event, {"@a:x.org": "Steve"}))

    def test_plain_matrix_html_is_not_forwarded(self) -> None:
        event = SimpleNamespace(source={"content": {
            "format": "org.matrix.custom.html", "formatted_body": "just text"}})
        self.assertIsNone(matrix_event_html(event, {}))

    def test_chat_content_uses_plugin_html_without_mentions(self) -> None:
        html = plugin_html({"message": {"plain": "hi", "html": "<b>hi</b><script>x</script>"}})
        content = game_chat_content("原版服", "Steve", "hi", [], message_html=html)
        self.assertEqual("[原版服]&lt;Steve&gt; <b>hi</b>", content["formatted_body"])
        self.assertEqual("[原版服]<Steve> hi", content["body"])


class QuietWindowTest(unittest.TestCase):
    def test_window_crossing_midnight(self) -> None:
        windows = QuietWindows.parse(["23:50-00:10"])
        tz = ZoneInfo("Asia/Shanghai")
        self.assertEqual(900, windows.seconds_remaining(datetime(2026, 1, 1, 23, 55, tzinfo=tz)))
        self.assertEqual(0, windows.seconds_remaining(datetime(2026, 1, 1, 0, 10, tzinfo=tz)))

    def test_invalid_window_rejected(self) -> None:
        with self.assertRaises(ValueError):
            QuietWindows.parse(["4:00~5:00"])


class YamlConfigTest(unittest.TestCase):
    def test_load_yaml_with_relative_paths_and_rooms(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yml"
            path.write_text(
                "matrix:\n"
                "  homeserver: https://matrix.example.org/\n"
                "  user_id: '@bot:example.org'\n"
                "  password: secret\n"
                "  room_id: '!main:example.org'\n"
                "  rooms:\n"
                "    death: '!death:example.org'\n"
                "health:\n"
                "  quiet_windows: ['04:00-04:30']\n"
                "  timezone: Asia/Shanghai\n",
                encoding="utf-8",
            )
            settings = Settings.load(path)
        self.assertEqual("https://matrix.example.org", settings.matrix_url)
        self.assertEqual(Path(directory) / "data/bridge.db", settings.database_path)
        self.assertEqual(60, settings.server_health_grace_seconds)
        self.assertEqual("!death:example.org", settings.room_for("death"))
        self.assertEqual("!main:example.org", settings.room_for("chat"))

    def test_bad_room_id_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yml"
            path.write_text(
                "matrix:\n  homeserver: https://m.example.org\n  user_id: '@b:x'\n"
                "  room_id: '!r:x'\n  rooms: {chat: 'not-a-room'}\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                Settings.load(path)


class ServiceAlpha2Test(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        settings = Settings(
            matrix_url="https://matrix.example.org",
            matrix_id="@bot:example.org",
            matrix_password="password",
            room_id="!main:example.org",
            ws_host="127.0.0.1",
            ws_port=8766,
            database_path=Path(self.directory.name) / "bridge.db",
            max_matrix_message_length=256,
            bind_token_ttl_seconds=600,
            unbound_reminder_cooldown_seconds=300,
            matrix_relay_group="main",
            binding_mode="scoped",
            admin_power_level=50,
            avatar_enabled=False,
            update_check_enabled=False,
            rooms={"server_status": "!ok-status:example.org"},
        )
        self.service = build_service(settings, Path(self.directory.name))
        self.client = FakeJoinClient()
        self.service.matrix_client = self.client
        self.service.database.save_server("vanilla", "原版服", "hash", "main")

    def tearDown(self) -> None:
        self.service.database.close()
        self.directory.cleanup()

    async def test_startup_report_goes_to_status_room(self) -> None:
        await self.service._join_configured_rooms()
        await self.service._apply_room_overrides("vanilla", {})
        await self.service._handle_server_startup("vanilla", {
            "startup": True, "pluginVersion": "0.5.0-alpha.2",
            "serverSoftware": "Paper", "minecraftVersion": "1.21.1",
            "pluginStatus": {"placeholderApi": "已启用", "pluginCount": 12},
        })
        await asyncio.gather(*self.service.background_tasks)
        sent = self.client.sent[-1]
        self.assertEqual("!ok-status:example.org", sent["room_id"])
        body = sent["content"]["body"]
        self.assertIn("服务器已启动", body)
        self.assertIn("Paper 1.21.1", body)
        self.assertIn("PlaceholderAPI：已启用", body)

    async def test_plugin_room_override_requires_successful_join(self) -> None:
        await self.service._join_configured_rooms()
        await self.service._apply_room_overrides("vanilla", {"rooms": {
            "chat": "!ok-chat:example.org", "death": "!denied:example.org",
            "advancement": "not-a-room",
        }})
        self.assertEqual("!ok-chat:example.org", self.service._room_for("vanilla", "chat"))
        self.assertEqual("!main:example.org", self.service._room_for("vanilla", "death"))
        self.assertEqual("!main:example.org", self.service._room_for("vanilla", "advancement"))
        self.assertEqual("!ok-status:example.org", self.service._room_for("vanilla", "server_status"))

    async def test_outage_alert_held_during_quiet_window(self) -> None:
        self.service.settings = replace(
            self.service.settings,
            server_health_grace_seconds=0.01,
            server_health_min_notice_interval_seconds=0.01,
        )
        remaining = [0.05]
        self.service._quiet_seconds_remaining = lambda: remaining.pop() if remaining else 0
        self.service._mark_server_connected("vanilla")
        self.service._mark_server_disconnected("vanilla")
        await asyncio.sleep(0.03)
        self.assertEqual([], self.client.sent)
        await asyncio.sleep(1.2)
        self.assertEqual(1, len(self.client.sent))
        self.assertIn("连接异常", self.client.sent[0]["content"]["body"])

    async def test_outage_ending_inside_quiet_window_is_silent(self) -> None:
        self.service.settings = replace(
            self.service.settings,
            server_health_grace_seconds=0.01,
            server_health_min_notice_interval_seconds=0.01,
        )
        self.service._quiet_seconds_remaining = lambda: 0.05
        self.service._mark_server_connected("vanilla")
        self.service._mark_server_disconnected("vanilla")
        await asyncio.sleep(0.03)
        self.service._mark_server_connected("vanilla")
        await asyncio.sleep(1.2)
        self.assertEqual([], self.client.sent)


class AliasTest(ServiceAlpha2Test):
    async def test_alias_resolved_and_joined(self) -> None:
        await self.service._apply_room_overrides("vanilla", {"rooms": {
            "chat": "#chat:example.org", "death": "#missing:example.org"}})
        self.assertEqual("!ok-alias-chat:example.org", self.service._room_for("vanilla", "chat"))
        self.assertEqual("!main:example.org", self.service._room_for("vanilla", "death"))

    async def test_main_room_alias(self) -> None:
        self.service.settings = replace(self.service.settings, room_id="#chat:example.org")
        self.service.main_room_id = ""
        await self.service._join_configured_rooms()
        self.assertEqual("!ok-alias-chat:example.org", self.service.main_room_id)

    async def test_unresolvable_main_alias_is_fatal(self) -> None:
        self.service.settings = replace(self.service.settings, room_id="#nope:example.org")
        with self.assertRaises(RuntimeError):
            await self.service._join_configured_rooms()


if __name__ == "__main__":
    unittest.main()
