"""2.10.0: sub-servers behind the proxy send their own chat again (message-format), the Matrix-side
"please bind" notice can be switched off, and matrix.ignored_users (other bots) are never reminded or
forwarded to the game while their # commands still work."""
# ruff: noqa: I001
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import tests.support  # noqa: F401 - puts the module sources on sys.path
from app.config import Settings
from app.modapi import CommandRequest
from tests.test_mcserver_proxy_network import SUBS, ProxyNetworkTest

LAYOUT = {"plain": "[大厅·VIP]<BotA> hi", "html": "<b>[大厅·VIP]</b>&lt;BotA&gt; hi"}


class ProxiedChatTest(ProxyNetworkTest):
    async def hello_new(self) -> None:
        await self.send("lobby", "hello", {"serverName": "大厅服",
                                           "features": ["bridge_policy", "module_request", "proxied", "proxied_chat"]})
        await self.send("solo", "hello", {"serverName": "独立服", "features": ["bridge_policy", "module_request"]})
        await self.send("proxy", "hello", {"serverName": "群组服", "role": "proxy", "serverSoftware": "BungeeCord",
                                           "features": ["bridge_policy", "module_request", "social", "proxy"],
                                           "subServers": SUBS})

    async def test_new_sub_server_keeps_its_chat_layout(self) -> None:
        await self.hello_new()
        self.assertTrue(self.policies("lobby")[-1]["proxied"])
        self.assertTrue(self.policies("lobby")[-1]["serverChat"])
        # the proxy's copy of lobby chat is left to lobby; survival has no plugin, so the proxy's line counts
        await self.send("proxy", "player_chat", {"playerName": "BotA", "server": "lobby", "message": {"plain": "hi"}})
        await self.send("lobby", "player_chat", {"playerName": "BotA", "message": {"plain": "hi", "layout": LAYOUT}})
        await self.send("proxy", "player_chat", {"playerName": "BotB", "server": "survival",
                                                 "message": {"plain": "yo"}})
        await self.send("proxy", "player_join", {"playerName": "BotA", "server": "lobby"})
        await self.send("lobby", "player_join", {"playerName": "BotA"})
        self.assertEqual(["[大厅·VIP]<BotA> hi", "[生存]<BotB> yo", "[大厅服]BotA上线了"], self.matrix)
        # lobby's own line is relayed to the standalone server, never back into the proxy's network
        relays = [m["payload"]["body"] for m in self.sockets["solo"].sent if m["type"] == "relay_message"]
        self.assertEqual(["hi", "yo"], relays)
        self.assertFalse([m for m in self.sockets["proxy"].sent if m["type"] == "relay_message"
                          and m["payload"]["source"]["serverId"] == "lobby"])

    async def test_old_sub_server_leaves_chat_to_the_proxy(self) -> None:
        await self.hello_all()
        self.assertFalse(self.policies("lobby")[-1]["serverChat"])
        await self.send("proxy", "player_chat", {"playerName": "BotA", "server": "lobby", "message": {"plain": "hi"}})
        await self.send("lobby", "player_chat", {"playerName": "BotA", "message": {"plain": "hi", "layout": LAYOUT}})
        self.assertEqual(["[大厅服]<BotA> hi"], self.matrix)

    async def test_proxy_takes_over_when_the_sub_server_plugin_is_gone(self) -> None:
        await self.hello_new()
        self.mc.servers.pop("lobby")
        await self.send("proxy", "player_chat", {"playerName": "BotA", "server": "lobby", "message": {"plain": "hi"}})
        self.assertEqual(["[大厅服]<BotA> hi"], self.matrix)

    async def test_binding_through_the_proxy_counts_for_the_sub_server(self) -> None:
        self.mc.settings = replace(self.mc.settings, unbound_send_chat=False)
        await self.hello_new()
        self.mc.database.save_binding("@a:example.org", "proxy", "BotA", None, "scoped")
        await self.send("lobby", "player_chat", {"playerName": "BotA", "message": {"plain": "hi", "layout": LAYOUT}})
        await self.send("lobby", "player_chat", {"playerName": "Nobody", "message": {"plain": "x"}})
        self.assertEqual(["[大厅·VIP]<BotA> hi"], self.matrix)


class IgnoredUsersTest(ProxyNetworkTest):
    def event(self, sender: str, body: str = "hello"):
        return SimpleNamespace(sender=sender, event_id="$e", body=body, source={"content": {"body": body}})

    def notices(self) -> list[str]:
        return [b for b in self.matrix if "还没有绑定" in b]

    async def asyncSetUp(self) -> None:
        sent = []

        async def notice(matrix_id, text, **kwargs):
            sent.append((matrix_id, text))
        self.mc._send_user_notice = notice
        self.notices_sent = sent

    async def test_ignored_account_is_not_reminded_or_forwarded(self) -> None:
        self.mc.settings = replace(self.mc.settings, matrix_ignored_users=("@otherbot:example.org",))
        self.mc.database.save_binding("@otherbot:example.org", "solo", "Robo", None, "scoped")
        room = SimpleNamespace(room_id="!room:example.org")
        await self.mc._on_room_text(room, self.event("@otherbot:example.org"), "@bot hi")
        await self.mc._on_room_media(room, self.event("@otherbot:example.org"), "[图片]")
        await self.mc._maybe_remind_unbound("@otherbot:example.org")
        self.assertFalse([m for s in self.sockets.values() for m in s.sent if m["type"] == "matrix_message"])
        self.assertEqual([], self.notices_sent)
        # everyone else is still forwarded and reminded
        await self.mc._on_room_text(room, self.event("@carol:example.org"), "hello")
        self.assertTrue([m for m in self.sockets["solo"].sent if m["type"] == "matrix_message"])
        self.assertEqual(["@carol:example.org"], [m for m, _ in self.notices_sent])

    async def test_reminder_switch(self) -> None:
        self.mc.settings = replace(self.mc.settings, unbound_reminder_enabled=False)
        await self.mc._maybe_remind_unbound("@carol:example.org")
        self.assertEqual([], self.notices_sent)

    async def test_ignored_account_commands_still_answer(self) -> None:
        self.mc.settings = replace(self.mc.settings, matrix_ignored_users=("@otherbot:example.org",))
        asked = []

        async def online(sender):
            asked.append(sender)
        self.mc._request_online_players = online
        await self.mc._on_command(CommandRequest(
            room=SimpleNamespace(room_id="!room:example.org"), event=self.event("@otherbot:example.org", "#list"),
            sender="@otherbot:example.org", text="#list", command="list", args=""))
        self.assertEqual(["@otherbot:example.org"], asked)
        self.assertEqual([], self.notices_sent)


class SettingsTest(unittest.TestCase):
    def load(self, matrix: dict, binding: dict | None = None) -> Settings:
        raw = {"matrix": {"homeserver": "https://m.example.org", "user_id": "@bot:example.org",
                          "password": "x", "room_id": "!r:example.org", **matrix},
               "binding": binding or {}}
        with tempfile.TemporaryDirectory() as root:
            return Settings.from_mapping(raw, Path(root))

    def test_defaults(self) -> None:
        settings = self.load({})
        self.assertTrue(settings.unbound_reminder_enabled)
        self.assertEqual((), settings.matrix_ignored_users)

    def test_values(self) -> None:
        settings = self.load({"ignored_users": ["@a:example.org", "@a:example.org", "", "@b:x.org"]},
                             {"unbound_reminder": False})
        self.assertFalse(settings.unbound_reminder_enabled)
        self.assertEqual(("@a:example.org", "@b:x.org"), settings.matrix_ignored_users)
        self.assertEqual(("@c:x.org",), self.load({"ignored_users": "@c:x.org"}).matrix_ignored_users)

    def test_bad_entries(self) -> None:
        with self.assertRaises(ValueError):
            self.load({"ignored_users": ["otherbot"]})
        with self.assertRaises(ValueError):
            self.load({"ignored_users": {"a": 1}})
        with self.assertRaises(ValueError):
            self.load({}, {"unbound_reminder": "no"})


if __name__ == "__main__":
    unittest.main()
