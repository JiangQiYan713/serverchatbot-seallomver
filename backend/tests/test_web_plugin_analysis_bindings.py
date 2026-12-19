"""2.7.2: optional-plugin analysis by role, "only a version bump" for this project's plugin,
Matrix bindings of an account."""
# ruff: noqa: I001
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.test_mcserver_proxy_network import ProxyNetworkTest

from module_mcserver.core.api import MinecraftAPI
from module_mcwebsite.plugins.catalog import missing_optional
from module_mcwebsite.plugins.latest import code_unchanged, plugin_code


class AnalysisTest(unittest.TestCase):
    def test_proxy_only_misses_luckperms(self) -> None:
        missing = missing_optional("proxy", {"MatrixChatBridge", "SkinsRestorer"}, {})
        self.assertEqual([["LuckPerms"]], [m["plugins"] for m in missing])

    def test_network_wide_features_are_covered_elsewhere(self) -> None:
        missing = {m["plugins"][0]: m for m in missing_optional("sub", {"ViaVersion", "LuckPerms"}, {"dynmap": ["生存服"]})}
        self.assertTrue(missing["dynmap"]["covered"])
        self.assertEqual(["生存服"], missing["dynmap"]["elsewhere"])
        self.assertFalse(missing["OpenInv"]["covered"])           # per server
        self.assertNotIn("ViaVersion", missing)
        self.assertIn("切服", missing["SkinsRestorer"]["feature"])  # sub-servers: skins live on the proxy

    def test_alternatives_count(self) -> None:
        missing = {tuple(m["plugins"]) for m in missing_optional("server", {"floodgate"}, {})}
        self.assertNotIn(("Geyser-Spigot", "floodgate"), missing)


class PluginCodeTest(unittest.TestCase):
    def test_marker(self) -> None:
        body = "notes\n<!-- plugin-code: paper=2.6.0 proxy=v2.7.0 -->\n"
        self.assertEqual({"paper": "2.6.0", "proxy": "2.7.0"}, plugin_code(body))
        self.assertEqual({}, plugin_code("no marker"))
        self.assertTrue(code_unchanged("2.6.1", "2.6.0"))
        self.assertTrue(code_unchanged("2.6.0", "2.6.0"))
        self.assertFalse(code_unchanged("2.5.0", "2.6.0"))


class BindingsTest(ProxyNetworkTest):
    def test_sub_server_is_told_proxied_while_the_proxy_is_connected(self) -> None:  # not again here
        pass

    def test_player_bindings(self) -> None:
        api = MinecraftAPI(self.mc)
        self.assertEqual([], api.player_bindings("Steve"))
        self.mc.database.save_binding("@steve:example.org", "lobby", "Steve", None, "offline")
        found = api.player_bindings("steve")
        self.assertEqual([{"matrixId": "@steve:example.org", "serverId": "lobby", "scope": "lobby"}], found)


if __name__ == "__main__":
    unittest.main()
