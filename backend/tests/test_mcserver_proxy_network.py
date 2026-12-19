"""2.6.0: BungeeCord / Waterfall networks (module_MCserver 1.7.0): the proxy edition connects as its own
server (role proxy) and owns chat / join / quit; linked sub-servers are told "proxied" and their copies
are dropped; the website lists networks and asks the proxy for skins only."""
# ruff: noqa: I001
import asyncio
import hashlib
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import build_core, module
from tests.test_mcserver_unbound_scope import settings
from tests.test_shell_modules_binding_migration import FakeMatrixClient, FakeWebSocket

from module_mcserver.core.api import MinecraftAPI
from module_mcserver.bridge.proxy import sub_server_state
from module_mcwebsite.servers.directory import ServerDirectory
from module_social.module import SocialModule


def envelope(server_id: str, type_: str, payload: dict) -> str:
    return json.dumps({"v": 2, "id": str(uuid.uuid4()), "type": type_, "timestamp": "2026-12-16T00:00:00Z",
                       "serverId": server_id, "payload": payload})


SUBS = [{"name": "lobby", "displayName": "大厅", "address": "/127.0.0.1:25601", "players": ["BotA"]},
        {"name": "survival", "displayName": "生存", "address": "/127.0.0.1:25602", "players": ["BotB", "Carl"]}]


class ProxyNetworkTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.core = build_core(settings(root, reconnect_guard_enabled=False, unbound_send_chat=True,
                                        unbound_send_join_quit=True, unbound_send_death=True), root)
        self.core.matrix_client = FakeMatrixClient()
        self.mc = module(self.core, "MCserver")
        self.matrix = []

        async def room(content, transaction_id=None, room_id=None, **kwargs):
            self.matrix.append(content["body"])
        self.mc._send_room_content = room
        self.sockets = {}
        for server_id, name in (("proxy", "群组服"), ("lobby", "大厅服"), ("solo", "独立服")):
            self.mc.database.save_server(server_id, name, hashlib.sha256(server_id.encode()).hexdigest(), "main")
            self.connect(server_id)

    def connect(self, server_id: str) -> FakeWebSocket:
        socket = FakeWebSocket()
        self.sockets[server_id] = socket
        self.mc.servers[server_id] = socket
        self.mc.connection_token_hashes[server_id] = hashlib.sha256(server_id.encode()).hexdigest()
        return socket

    def tearDown(self) -> None:
        self.mc.database.close()
        self.core.database.close()
        self.directory.cleanup()

    async def send(self, server_id: str, type_: str, payload: dict) -> None:
        await self.mc._process_minecraft_message(self.sockets[server_id], envelope(server_id, type_, payload), server_id)
        await asyncio.sleep(0)

    def policies(self, server_id: str) -> list[dict]:
        return [m["payload"] for m in self.sockets[server_id].sent if m["type"] == "bridge_policy"]

    async def hello_all(self) -> None:
        await self.send("lobby", "hello", {"serverName": "大厅服", "features": ["bridge_policy", "module_request"]})
        await self.send("solo", "hello", {"serverName": "独立服", "features": ["bridge_policy", "module_request"]})
        await self.send("proxy", "hello", {"serverName": "群组服", "role": "proxy", "serverSoftware": "BungeeCord",
                                           "features": ["bridge_policy", "module_request", "social", "proxy"],
                                           "subServers": SUBS})

    async def test_sub_server_is_told_proxied_while_the_proxy_is_connected(self) -> None:
        await self.hello_all()
        self.assertFalse(self.policies("lobby")[0]["proxied"])
        self.assertEqual({"proxied": True, "proxy": "群组服"},
                         {k: self.policies("lobby")[-1][k] for k in ("proxied", "proxy")})
        self.assertEqual(1, len(self.policies("solo")))   # solo is not in the network
        self.assertEqual({"lobby"}, self.mc._proxied_ids())
        # the proxy goes away: lobby works on its own again
        self.mc.servers.pop("proxy")
        await self.mc._proxy_disconnected("proxy")
        self.assertFalse(self.policies("lobby")[-1]["proxied"])
        self.assertEqual(set(), self.mc._proxied_ids())

    async def test_proxy_events_are_labelled_and_sub_server_copies_dropped(self) -> None:
        await self.hello_all()
        await self.send("proxy", "player_join", {"playerName": "BotA", "server": "lobby"})
        await self.send("proxy", "player_chat", {"playerName": "BotB", "server": "survival", "message": {"plain": "hi"}})
        await self.send("lobby", "player_chat", {"playerName": "BotA", "message": {"plain": "副本"}})
        await self.send("lobby", "player_death", {"playerName": "BotA", "message": {"plain": "BotA fell"}})
        self.assertEqual(["[大厅服]BotA上线了", "[生存]<BotB> hi", "[大厅服]BotA fell"], self.matrix)
        # the chat is relayed to the standalone server, not to lobby (the proxy relays inside the network)
        relays = [m for m in self.sockets["solo"].sent if m["type"] == "relay_message"]
        self.assertEqual([("生存", "hi")], [(r["payload"]["source"]["displayName"], r["payload"]["body"]) for r in relays])
        self.assertFalse([m for m in self.sockets["lobby"].sent if m["type"] == "relay_message"])
        # the dropped copy is still acknowledged so the plugin does not resend it
        self.assertTrue([m for m in self.sockets["lobby"].sent if m["type"] == "ack"])

    async def test_group_messages_go_to_the_proxy_not_to_its_sub_servers(self) -> None:
        await self.hello_all()
        self.assertEqual({"proxy", "solo"}, set(self.mc._connected_servers_in_group("main")))
        await self.mc._request_online_players("@alice:example.org")
        asked = {sid for sid, s in self.sockets.items() if any(m["type"] == "query_list_request" for m in s.sent)}
        self.assertEqual({"proxy", "solo"}, asked)
        await self.send("proxy", "query_list_response", {
            "onlineCount": 3, "playerList": ["BotA", "BotB", "Carl"],
            "servers": {"lobby": ["BotA"], "survival": ["BotB", "Carl"]}, "requestId": "x"})

    async def test_networks_listing_and_persistence(self) -> None:
        await self.hello_all()
        api = MinecraftAPI(self.mc)
        [network] = api.networks()
        self.assertEqual(("proxy", "群组服", True, 3), (network["proxyId"], network["displayName"], network["online"],
                                                       network["onlineCount"]))
        self.assertEqual([("lobby", "大厅服", "lobby", True, 1), ("survival", "生存", None, False, 2)],
                         [(s["name"], s["displayName"], s["serverId"], s["pluginOnline"], s["onlineCount"])
                          for s in network["servers"]])
        info = {s["serverId"]: s for s in api.servers()}
        self.assertEqual(("proxy", "proxy"), (info["proxy"]["role"], info["lobby"]["proxiedBy"]))
        known = {s["serverId"]: s for s in api.known_servers()}
        self.assertEqual("proxy", known["proxy"]["role"])
        # proxy_status updates the players
        await self.send("proxy", "proxy_status", {"subServers": [{**SUBS[0], "players": []}, SUBS[1]]})
        self.assertEqual(2, api.networks()[0]["onlineCount"])
        # offline: the last list is kept (without players)
        self.mc.servers.pop("proxy")
        await self.mc._proxy_disconnected("proxy")
        [network] = api.networks()
        self.assertFalse(network["online"])
        self.assertEqual(["lobby", "survival"], [s["name"] for s in network["servers"]])
        self.assertEqual(0, network["onlineCount"])

    async def test_sub_server_state_from_the_proxy_ping(self) -> None:
        await self.hello_all()
        self.mc.database.save_server("creative", "创造服", "hash", "main")   # registered, plugin not connected
        await self.send("proxy", "proxy_status", {"subServers": [
            {**SUBS[0], "reachable": False, "pingError": "ConnectException: refused"},   # lobby: plugin connected
            {**SUBS[1], "reachable": True, "pingMs": 3},                                  # survival: no plugin
            {"name": "creative", "reachable": True, "players": []},                       # registered, plugin off
            {"name": "minigames", "reachable": False, "players": []},                     # not running
            {"name": "old", "players": []}]})                                             # older proxy: no ping
        subs = {s["name"]: s for s in MinecraftAPI(self.mc).networks()[0]["servers"]}
        self.assertEqual({"lobby": "unreachable", "survival": "no_plugin", "creative": "plugin_offline",
                          "minigames": "down", "old": "unknown"}, {n: s["state"] for n, s in subs.items()})
        self.assertEqual((3, "ConnectException: refused"), (subs["survival"]["pingMs"], subs["lobby"]["pingError"]))
        # the ping result is live data: not kept for the offline listing
        self.mc.servers.pop("proxy")
        await self.mc._proxy_disconnected("proxy")
        subs = {s["name"]: s for s in MinecraftAPI(self.mc).networks()[0]["servers"]}
        self.assertEqual("ok", subs["lobby"]["state"])          # its own plugin is still connected
        self.assertEqual("unknown", subs["survival"]["state"])
        self.assertIsNone(subs["survival"]["reachable"])

    def test_state_table(self) -> None:
        cases = {(True, True, True): "ok", (None, True, True): "ok", (False, True, True): "unreachable",
                 (True, False, False): "no_plugin", (True, True, False): "plugin_offline",
                 (False, False, False): "down", (False, True, False): "down", (None, False, False): "unknown"}
        for (reachable, linked, online), state in cases.items():
            self.assertEqual(state, sub_server_state(reachable, linked, online), (reachable, linked, online))

    async def test_binding_on_the_sub_server_counts_for_proxy_events(self) -> None:
        from dataclasses import replace
        self.mc.settings = replace(self.mc.settings, unbound_send_chat=False)
        self.mc.database.save_binding("@alice:example.org", "lobby", "BotA", None, "lobby")
        await self.hello_all()
        await self.send("proxy", "player_chat", {"playerName": "BotA", "server": "lobby", "message": {"plain": "绑定了"}})
        await self.send("proxy", "player_chat", {"playerName": "Nobody", "server": "lobby", "message": {"plain": "未绑定"}})
        self.assertEqual(["[大厅服]<BotA> 绑定了"], [m for m in self.matrix if "<" in m])


class Directory(ServerDirectory):
    def __init__(self, servers, networks=()):
        self.options = SimpleNamespace(data_servers=(), server_id="")
        self._api = SimpleNamespace(servers=lambda: servers, networks=lambda: list(networks))

    def minecraft(self):
        return self._api


def server(server_id, role="server", **integrations):
    return {"serverId": server_id, "displayName": server_id, "features": ["module_request"], "role": role,
            "integrations": integrations, "proxiedBy": None}


class WebsiteDirectoryTest(unittest.TestCase):
    def test_networks_from_an_older_module_get_a_state(self) -> None:
        directory = Directory([], [{"proxyId": "p", "servers": [{"name": "a", "pluginOnline": True},
                                                                {"name": "b", "pluginOnline": False},
                                                                {"name": "c", "state": "down", "pingError": "x"}]}])
        subs = directory.networks()[0]["servers"]
        self.assertEqual(["ok", "no_plugin", "down"], [s["state"] for s in subs])
        self.assertEqual({"state": "down", "pingMs": None, "pingError": "x"}, directory.sub_server_view(subs[2]))

    def test_proxy_answers_skins_only(self) -> None:
        directory = Directory([server("proxy", "proxy", SkinsRestorer="15.9"),
                               server("lobby", AuthMe="5.6", SkinsRestorer="15.9"), server("survival")])
        self.assertEqual(["lobby", "survival"], [s["serverId"] for s in directory.data_servers()])
        self.assertEqual(["proxy"], [s["serverId"] for s in directory.data_servers("SkinsRestorer")])
        self.assertEqual("lobby", directory.auth_server()["serverId"])
        self.assertEqual("15.9", directory._integrations()["SkinsRestorer"])

    def test_sub_servers_keep_skins_without_a_proxy_skinsrestorer(self) -> None:
        directory = Directory([server("proxy", "proxy"), server("lobby", SkinsRestorer="15.9")])
        self.assertEqual(["lobby"], [s["serverId"] for s in directory.data_servers("SkinsRestorer")])
        self.assertEqual("lobby", directory.auth_server()["serverId"])


class SocialProxyTest(unittest.TestCase):
    def test_lines_from_the_proxy_carry_their_sub_server(self) -> None:
        networks = [{"proxyId": "proxy", "online": True, "servers": [
            {"name": "lobby", "displayName": "大厅", "serverId": "lobby"},
            {"name": "survival", "displayName": "生存", "serverId": None}]}]
        minecraft = SimpleNamespace(
            networks=lambda: networks,
            known_servers=lambda: [{"serverId": "proxy", "displayName": "群组服", "online": True}],
            servers=lambda: [{"serverId": "proxy", "features": ["social"], "proxiedBy": None},
                             {"serverId": "lobby", "features": ["social"], "proxiedBy": "proxy"}])
        social = SocialModule.__new__(SocialModule)
        social._directory = (0.0, {})
        social.minecraft = lambda: minecraft
        self.assertEqual("lobby", social.message_server("proxy", {"server": "lobby"}))
        self.assertEqual("proxy/survival", social.message_server("proxy", {"server": "survival"}))
        self.assertEqual("solo", social.message_server("solo", {"server": "x"}))
        self.assertEqual("生存", social.server_name("proxy/survival"))
        self.assertEqual(["proxy"], [s["serverId"] for s in social.social_servers()])


if __name__ == "__main__":
    unittest.main()
