"""2.7.0: join order and AuthMe auth servers reported by the proxy, the plugin check by role,
relay groups with names and one public-channel view per group."""
# ruff: noqa: I001
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.test_mcserver_proxy_network import SUBS, Directory, ProxyNetworkTest, server

from module_mcserver.core.api import MinecraftAPI
from module_mcwebsite.plugins.catalog import REQUIRED_BY_ROLE, classify
from module_social.module import SocialModule
from module_social.store import PUBLIC_CHANNEL, SocialStore


class NetworkLayoutTest(ProxyNetworkTest):
    async def test_priority_and_auth_servers_from_the_proxy(self) -> None:
        await self.hello_all()
        await self.send("proxy", "proxy_status", {"subServers": [
            {**SUBS[0], "priority": 0, "authServer": True}, {**SUBS[1], "priority": -1, "authServer": False},
            {"name": "old", "players": []}]})
        subs = {s["name"]: s for s in MinecraftAPI(self.mc).networks()[0]["servers"]}
        self.assertEqual((0, True), (subs["lobby"]["priority"], subs["lobby"]["authServer"]))
        self.assertEqual((-1, False), (subs["survival"]["priority"], subs["survival"]["authServer"]))
        self.assertEqual((-1, None), (subs["old"]["priority"], subs["old"]["authServer"]))
        self.assertEqual("main", MinecraftAPI(self.mc).networks()[0]["relayGroup"])

    async def test_relay_groups_and_their_names(self) -> None:
        api = MinecraftAPI(self.mc)
        self.mc.database.save_server("pvp", "PVP", "hash", "arena")
        groups = api.groups()
        self.assertEqual(["main", "arena"], [g["id"] for g in groups])
        self.assertTrue(groups[0]["matrix"])
        self.assertEqual(["pvp"], groups[1]["servers"])
        api.rename_group("arena", "竞技场")
        self.assertEqual("竞技场", api.group_name("arena"))
        with self.assertRaises(ValueError):
            api.rename_group("main", "竞技场")          # names are unique
        with self.assertRaises(ValueError):
            api.rename_group("nope", "x")
        api.rename_group("arena", "")
        self.assertEqual("arena", api.group_name("arena"))
        await self.mc._server_console("group main 主服")
        self.assertEqual("主服", api.group_name("main"))
        await self.mc._server_console("group main -")
        self.assertEqual("main", api.group_name("main"))
        self.assertEqual("main", [s for s in api.servers() if s["serverId"] == "lobby"][0]["relayGroup"])


class AuthServerTest(unittest.TestCase):
    def test_auth_servers_first_in_join_order(self) -> None:
        networks = [{"proxyId": "proxy", "servers": [
            {"name": "survival", "serverId": "survival", "authServer": False, "priority": 0},
            {"name": "login2", "serverId": "login2", "authServer": True, "priority": 2},
            {"name": "login1", "serverId": "login1", "authServer": True, "priority": 1}]}]
        directory = Directory([server("proxy", "proxy"), server("survival", AuthMe="5.6"),
                               server("login2", AuthMe="5.6"), server("login1", AuthMe="5.6")], networks)
        self.assertEqual("login1", directory.auth_server()["serverId"])

    def test_network_waits_for_a_server_with_authme(self) -> None:
        networks = [{"proxyId": "proxy", "servers": [
            {"name": "lobby", "displayName": "大厅", "serverId": "lobby", "authServer": True, "priority": 0},
            {"name": "survival", "serverId": "survival", "authServer": False, "priority": 1}]}]
        directory = Directory([server("proxy", "proxy"), server("survival", PlaceholderAPI="2.11")], networks)
        self.assertIsNone(directory.auth_server())                 # lobby has not reconnected yet
        self.assertEqual(["大厅"], directory.expected_auth_servers())
        self.assertIn("认证子服 大厅", directory.login_state()[1])
        directory = Directory([server("proxy", "proxy"), server("survival", PlaceholderAPI="2.11"),
                               server("lobby", AuthMe="5.6", PlaceholderAPI="2.11")], networks)
        self.assertEqual("lobby", directory.auth_server()["serverId"])   # picked as soon as it connects

    def test_without_authmebungee_the_first_server_with_authme(self) -> None:
        directory = Directory([server("a"), server("b", AuthMe="5.6")])
        self.assertEqual("b", directory.auth_server()["serverId"])


class PluginRolesTest(unittest.TestCase):
    def test_rules_by_role(self) -> None:
        self.assertEqual("required", classify({"name": "AuthMeBungee"}, set(), "proxy")[0])
        self.assertEqual("required", classify({"name": "SkinsRestorer"}, set(), "proxy")[0])
        self.assertEqual("unrelated", classify({"name": "AuthMe"}, set(), "proxy")[0])
        self.assertEqual("unrelated", classify({"name": "ViaVersion"}, set(), "proxy")[0])
        self.assertEqual("optional", classify({"name": "AuthMe"}, set(), "sub")[0])
        self.assertEqual("required", classify({"name": "AuthMe"}, set(), "auth")[0])
        self.assertEqual("required", classify({"name": "AuthMe"}, set(), "server")[0])
        self.assertEqual("optional", classify({"name": "SkinsRestorer"}, set(), "sub")[0])
        self.assertNotIn("AuthMe", REQUIRED_BY_ROLE["sub"])
        self.assertEqual(("AuthMeBungee", "SkinsRestorer"), REQUIRED_BY_ROLE["proxy"])


class PublicChannelGroupsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = SocialStore(Path(self.directory.name) / "social.db")
        self.said = []
        servers = [{"serverId": "proxy", "features": ["social"], "proxiedBy": None, "relayGroup": "main"},
                   {"serverId": "pvp", "features": ["social"], "proxiedBy": None, "relayGroup": "arena"},
                   {"serverId": "old", "features": ["social"], "proxiedBy": None}]

        async def request(server_id, action, data, timeout=10):
            self.said.append((server_id, action))
            return {}
        self.minecraft = SimpleNamespace(
            servers=lambda: servers, RequestError=RuntimeError, request=request,
            groups=lambda: [{"id": "main", "name": "主服", "matrix": True, "servers": []},
                            {"id": "arena", "name": "竞技场", "matrix": False, "servers": ["pvp"]}])
        social = SocialModule.__new__(SocialModule)
        social.store = self.store
        social.minecraft = lambda: self.minecraft
        social.options = SimpleNamespace(game_format="", game_prefix="")
        self.social = social

    def tearDown(self) -> None:
        self.store.close()
        self.directory.cleanup()

    def test_routes(self) -> None:
        social = self.social
        self.assertEqual("main", social.default_group())
        self.assertEqual(["main", ""], social.group_routes("main"))
        self.assertEqual(["arena"], social.group_routes("arena"))
        self.assertEqual("arena", social.server_group("pvp"))
        self.assertEqual("main", social.server_group("old"))   # older MCserver: the default group
        self.store.add_message(PUBLIC_CHANNEL, "A", "text", "old", "old")
        self.store.add_message(PUBLIC_CHANNEL, "B", "game", "fight", "fight", route="arena")
        self.store.add_message(PUBLIC_CHANNEL, "C", "game", "hi", "hi", route="main")
        main = [m["plain"] for m in self.store.messages(PUBLIC_CHANNEL, routes=social.group_routes("main"))]
        arena = [m["plain"] for m in self.store.messages(PUBLIC_CHANNEL, routes=social.group_routes("arena"))]
        self.assertEqual((["old", "hi"], ["fight"]), (main, arena))
        self.assertEqual(1, self.store.unread(PUBLIC_CHANNEL, "x", 0, ["arena"]))
        self.assertTrue(self.store.has_messages(PUBLIC_CHANNEL, above=0, routes=["arena"]))
        self.assertFalse(self.store.has_messages(PUBLIC_CHANNEL, below=2, routes=["arena"]))
        self.assertEqual(["fight"], [m["plain"] for m in self.store.search_messages(PUBLIC_CHANNEL, kind="game", routes=["arena"])])

    async def test_website_lines_go_to_the_group_servers(self) -> None:
        social = self.social
        social.bridge_settings = lambda: {}
        social.social_servers = lambda: [s for s in self.minecraft.servers()]
        self.assertEqual(1, await social.say_in_game("A", "x", "arena"))
        self.assertEqual([("pvp", "social.say")], self.said)
        self.said.clear()
        self.assertEqual(2, await social.say_in_game("A", "x"))          # default group: main (+ unknown group)
        self.assertEqual({"proxy", "old"}, {s for s, _ in self.said})

    async def test_game_lines_are_routed_by_server_group(self) -> None:
        social = self.social
        social.bridge_settings = lambda: {}
        social.website = lambda: None
        social.message_server = lambda server_id, payload: server_id
        await social.on_game_event("pvp", "social_chat", {"player": "Steve", "text": "gg"})
        self.assertEqual("arena", self.store.messages(PUBLIC_CHANNEL)[-1]["route"])

    def test_read_position_per_group(self) -> None:
        self.assertIsNone(self.store.group_read(PUBLIC_CHANNEL, "Steve", "arena"))
        self.store.set_group_read(PUBLIC_CHANNEL, "Steve", "arena", 5)
        self.store.set_group_read(PUBLIC_CHANNEL, "steve", "arena", 3)      # never goes back
        self.store.set_group_read(PUBLIC_CHANNEL, "Steve", "main", 2)
        self.assertEqual((5, 2), (self.store.group_read(PUBLIC_CHANNEL, "STEVE", "arena"),
                                  self.store.group_read(PUBLIC_CHANNEL, "Steve", "main")))

    def test_without_groups_api_one_group(self) -> None:
        self.minecraft = SimpleNamespace(servers=lambda: [])
        self.assertEqual([{"id": "", "name": "", "matrix": True}], self.social.channel_groups())
        self.assertEqual(["", ""], self.social.group_routes(""))


if __name__ == "__main__":
    unittest.main()
