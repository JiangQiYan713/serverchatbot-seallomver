"""module_coreprotect: CoreProtect lookups and rollbacks through the plugin, who may, the limits; 1.1.0-beta.1: every
kind of record, required / optional fields, the old request for plugins before 2.12.0-beta.16."""
# ruff: noqa: I001
import unittest

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import module

import tests.test_web_roles_owner_social as social_tests


class CoreProtectMinecraft(social_tests.SocialMinecraft):
    """survival has CoreProtect and a new plugin; lobby has CoreProtect and an old plugin."""

    def __init__(self) -> None:
        super().__init__()
        self.cp_requests: list[tuple[str, str, dict]] = []
        self.rights = {"opal": {"lookup": True, "rollback": False, "restore": False}}
        self.kinds_on: set[str] = set()      # servers with a 2.12.0-beta.16 plugin

    def servers(self):
        result = super().servers()
        for server in result:
            server["integrations"] = {**server["integrations"], "CoreProtect": "25.0"}
            if server["serverId"] == "survival":
                server["features"] = [*server["features"], "coreprotect"]
            if server["serverId"] in self.kinds_on:
                server["features"] = [*server["features"], "coreprotect_kinds"]
        return result

    async def request(self, server_id, action, data, timeout=10):
        if not action.startswith("coreprotect."):
            return await super().request(server_id, action, data, timeout)
        self.cp_requests.append((server_id, action, data))
        rights = {k: True for k in ("lookup", "rollback", "restore")} if data["owner"] else \
            self.rights.get(data["player"].casefold(), {})
        need = action.split(".")[1]
        if action == "coreprotect.info":
            return {"installed": True, "enabled": True, "version": "25.0", "worlds": ["world", "world_nether"], "rights": rights}
        if not rights.get({"lookup": "lookup", "rollback": "rollback", "restore": "restore"}[need]):
            raise self.RequestError(f"你在这台服务器上没有 coreprotect.{need} 权限")
        if action == "coreprotect.lookup":
            return {"rows": [{"player": "Alex", "time": 1, "action": "break", "block": "minecraft:diamond_ore",
                              "world": "world", "x": 1, "y": 12, "z": 3, "rolledBack": False}], "page": data["page"], "more": False}
        return {"changed": 7}


class CoreProtectWebTest(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = CoreProtectMinecraft
        CoreProtectMinecraft.__init__(self.minecraft)
        self.minecraft.ops_on = {"survival": {"opal", "boss"}, "lobby": {"boss"}}
        self.cp = module(self.core, "coreprotect")
        await self.cp.start()

    async def asyncTearDown(self) -> None:
        await self.cp.stop()
        await super().asyncTearDown()

    async def test_lookup_rollback_rights(self) -> None:
        steve, opal, boss = (await self.as_player("steve", elevate=False), await self.as_player("opal", elevate=False),
                             await self.as_player("boss"))
        await self.api(steve, "GET", "/api/ext/coreprotect/servers", expect=403)            # not an OP anywhere
        widget = await self.api(opal, "GET", "/api/widget/coreprotect_lookup")
        self.assertEqual([("survival", True)], [(s["id"], s["supported"]) for s in widget["servers"]])
        await self.api(opal, "GET", "/api/ext/coreprotect/info?server=lobby", expect=403)   # not OP there
        boss_servers = (await self.api(boss, "GET", "/api/ext/coreprotect/servers"))["servers"]
        self.assertEqual({"survival": True, "lobby": False}, {s["id"]: s["supported"] for s in boss_servers})
        await self.api(boss, "GET", "/api/ext/coreprotect/info?server=lobby", expect=409)   # plugin too old
        info = await self.api(opal, "GET", "/api/ext/coreprotect/info?server=survival")
        self.assertEqual({"lookup": True, "rollback": False, "restore": False}, info["rights"])
        rows = await self.api(opal, "POST", "/api/ext/coreprotect/lookup",
                              {"server": "survival", "time": 86400, "users": "Alex, #tnt", "include": "Diamond_Ore",
                               "actions": ["break"], "radius": 10, "world": "world", "x": 0, "y": 64, "z": 0})
        self.assertEqual("Alex", rows["rows"][0]["player"])
        sent = self.minecraft.cp_requests[-1][2]
        self.assertEqual((["Alex", "#tnt"], ["diamond_ore"], "opal", False, 10, "world"),
                         (sent["users"], sent["blocks"], sent["player"].casefold(), sent["owner"], sent["radius"], sent["world"]))
        await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", "time": 0}, expect=400)
        await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", "time": 60, "users": "bad name!"}, expect=400)
        await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", "time": 60, "radius": 999,
                                                                     "world": "world", "x": 0, "y": 64, "z": 0}, expect=400)
        # a plugin before 2.12.0-beta.16: the old request, block / click / kill only
        self.assertEqual(["break"], sent["actions"])
        self.assertNotIn("kind", sent)
        info = await self.api(opal, "GET", "/api/ext/coreprotect/info?server=survival")
        self.assertEqual(["block", "click", "kill"], info["kinds"])
        await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", "time": 60, "kind": "click"})
        self.assertEqual(["interact"], self.minecraft.cp_requests[-1][2]["actions"])
        await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", "time": 60, "kind": "command"}, expect=409)
        # the plugin refuses opal's rollback (no coreprotect.rollback); never the whole server; at most 30 days
        await self.api(opal, "POST", "/api/ext/coreprotect/rollback", {"server": "survival", "time": 3600, "users": "Alex"}, expect=502)
        await self.api(boss, "POST", "/api/ext/coreprotect/rollback", {"server": "survival", "time": 3600}, expect=400)
        await self.api(boss, "POST", "/api/ext/coreprotect/rollback", {"server": "survival", "time": 31 * 86400, "users": "Alex"}, expect=400)
        done = await self.api(boss, "POST", "/api/ext/coreprotect/rollback", {"server": "survival", "time": 3600, "users": "Alex"})
        self.assertEqual(7, done["changed"])
        self.assertTrue(self.minecraft.cp_requests[-1][2]["owner"])
        audit = await self.api(boss, "GET", "/api/audit?scope=all&limit=50")
        entry = next(e for e in audit["entries"] if e["action"] == "coreprotect.rollback")
        self.assertEqual(7, entry["detail"]["changed"])

    async def test_kinds_and_required_fields(self) -> None:
        self.minecraft.kinds_on = {"survival"}
        opal, boss = await self.as_player("opal", elevate=False), await self.as_player("boss")
        widget = await self.api(opal, "GET", "/api/widget/coreprotect_lookup")
        self.assertIn("command", widget["kinds"])
        self.assertEqual("opal", widget["me"].casefold())
        self.assertTrue(widget["kinds"]["username"]["needs_user"])

        async def lookup(expect=200, **data):
            return await self.api(opal, "POST", "/api/ext/coreprotect/lookup", {"server": "survival", **data}, expect=expect)

        rows = await lookup(kind="command", time=3600, users=["Alex"], textStarts=["/give"])
        self.assertEqual("command", rows["kind"])
        sent = self.minecraft.cp_requests[-1][2]
        self.assertEqual(("command", ["/give"], ["Alex"]), (sent["kind"], sent["textStarts"], sent["users"]))
        await lookup(kind="session", time=3600, actions=["login"], world="world_nether")   # a whole world: no radius
        self.assertEqual(("world_nether", 0), (self.minecraft.cp_requests[-1][2]["world"], self.minecraft.cp_requests[-1][2]["radius"]))
        # required
        await lookup(kind="command", expect=400)                                          # time
        await lookup(kind="username", time=60, expect=400)                                # a player
        await lookup(kind="block", time=60, radius=5, world="world", x=1, z=1, expect=400)   # y with a radius
        await lookup(kind="block", time=60, radius=5, x=1, y=1, z=1, expect=400)            # the world with a radius
        # not taken by that kind
        await lookup(kind="chat", time=60, include=["stone"], expect=400)
        await lookup(kind="block", time=60, textStarts=["/give"], expect=400)
        await lookup(kind="command", time=60, textStarts=["/g"], expect=400)               # at least 3 characters
        await lookup(kind="username", time=60, users=["Alex"], world="world", expect=400)
        await lookup(kind="block", time=60, actions=["login"], expect=400)
        await lookup(kind="nope", time=60, expect=400)
        # rollbacks / restores: block and kill only, never spawns, never a whole world, a player or a radius
        async def rollback(expect, **data):
            return await self.api(boss, "POST", "/api/ext/coreprotect/rollback", {"server": "survival", "time": 3600, **data}, expect=expect)

        await rollback(400, kind="container", users=["Alex"])
        await rollback(400, kind="kill", users=["Alex"], actions=["spawn"])
        await rollback(400, kind="block", world="world")
        done = await rollback(200, kind="kill", users=["Alex"], include=["zombie"])
        self.assertEqual(7, done["changed"])
        self.assertEqual(("kill", ["zombie"]), (self.minecraft.cp_requests[-1][2]["kind"], self.minecraft.cp_requests[-1][2]["include"]))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(CoreProtectWebTest(name) for name in vars(CoreProtectWebTest)
                              if name.startswith("test_") and callable(getattr(CoreProtectWebTest, name)))
