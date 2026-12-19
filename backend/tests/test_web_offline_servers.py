"""2.5.3: servers that are offline keep their name (module_MCserver's known_servers): grey
in the chat, listed in jcoin's task editor; the profile popup's 3D skin is a switch."""
# ruff: noqa: I001
import unittest
from types import SimpleNamespace

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcserver.core.api import MinecraftAPI

import tests.test_social_css_check_profiles_teams as previous
import tests.test_web_registration_task_rewards as register_tests

S = "/api/ext/social/"
J = "/api/ext/jcoin/"


class KnownServersTest(unittest.TestCase):
    def test_registered_servers_with_their_state(self) -> None:
        rows = [SimpleNamespace(server_id="main", display_name="主服", enabled=True, last_seen="2026-12-15T10:00:00+00:00"),
                SimpleNamespace(server_id="lobby", display_name="", enabled=False, last_seen=None)]
        module = SimpleNamespace(database=SimpleNamespace(all_servers=lambda: rows),
                                 connected_server_info=lambda: [{"serverId": "lobby", "displayName": "登录服"},
                                                                {"serverId": "new", "displayName": "新服"}])
        known = MinecraftAPI(module).known_servers()
        self.assertEqual([("main", "主服", False, True), ("lobby", "lobby", True, False), ("new", "新服", True, True)],
                         [(s["serverId"], s["displayName"], s["online"], s["enabled"]) for s in known])
        self.assertEqual("2026-12-15T10:00:00+00:00", known[0]["lastSeen"])


class OfflineMinecraft(register_tests.RegisterMinecraft):
    """survival can go offline; the backend still knows it (and an old server "main")."""

    def __init__(self) -> None:
        super().__init__()
        self.offline: set[str] = set()

    def servers(self):
        return [s for s in super().servers() if s["serverId"] not in self.offline]

    def known_servers(self):
        online = {s["serverId"] for s in self.servers()}
        names = {"survival": "生存服", "lobby": "登录服", "main": "主服"}
        return [{"serverId": sid, "displayName": name, "online": sid in online, "enabled": True, "lastSeen": None}
                for sid, name in names.items()]


class Website260Test(previous.Website250Test):
    for _name in [n for n in dir(previous.Website250Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft = OfflineMinecraft()
        self.core.services["minecraft"] = self.minecraft

    async def test_game_messages_keep_the_server_name_offline(self) -> None:
        alex = await self.as_player("Alex")
        await self.api(alex, "POST", S + "channel/1/join")
        for server in ("survival", "main", "gone"):
            await self.social.on_game_event(server, "social_chat", {"player": "Notch", "text": server, "line": f"<Notch> {server}"})
        self.social._directory = (0.0, {})
        game = lambda messages: {m["server"]: (m["serverName"], m["serverOnline"]) for m in messages if m["kind"] == "game"}  # noqa: E731
        seen = game((await self.api(alex, "GET", S + "channel/1"))["messages"])
        self.assertEqual(("生存服", True), seen["survival"])
        self.assertEqual(("主服", False), seen.get("main"))
        if "gone" in seen:
            self.assertEqual(("OfflineServer", False), seen["gone"])
        self.minecraft.offline.add("survival")
        self.social._directory = (0.0, {})
        seen = game((await self.api(alex, "GET", S + "channel/1"))["messages"])
        self.assertEqual(("生存服", False), seen["survival"])          # the name stays, grey in the page

    async def test_jcoin_lists_offline_servers(self) -> None:
        boss = await self.as_player("boss")
        self.minecraft.offline.add("survival")
        view = await self.api(boss, "GET", "/api/widget/jcoin_admin")
        servers = {s["id"]: (s["name"], s["online"]) for s in view["servers"]}
        self.assertEqual({"survival": ("生存服", False), "lobby": ("登录服", True), "main": ("主服", False)}, servers)

    async def test_profile_3d_skin_switch(self) -> None:
        alex, steve = await self.as_player("Alex"), await self.as_player("steve")
        await self.api(alex, "PUT", S + "privacy", {"profile_view": "everyone"})
        mine = await self.api(alex, "GET", "/api/widget/social_profile")
        self.assertTrue(mine["showSkin"])                               # on by default
        settings = self.web.store.settings("Alex")
        self.web.store.save_settings("Alex", {**settings, "viewer": {"pose": "wave"}})
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": ""})
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual((True, {"pose": "wave"}), (view["showSkin"], view["skin3d"]))
        await self.api(alex, "PUT", S + "profile", {"markdown": "hi", "gender": "secret", "status": "", "showSkin": False})
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual((False, {}), (view["showSkin"], view["skin3d"]))
        # an older page saves without showSkin: the choice stays
        await self.api(alex, "PUT", S + "profile", {"markdown": "{{skin_3D}}", "gender": "secret", "status": ""})
        view = await self.api(steve, "GET", S + "profile/Alex")
        self.assertEqual((False, {"pose": "wave"}), (view["showSkin"], view["skin3d"]))   # the old variable still works


if __name__ == "__main__":
    unittest.main()
