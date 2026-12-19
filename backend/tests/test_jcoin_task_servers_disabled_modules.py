"""2.9.0: modules switched off by "--", the --fake debugging module, historical servers for OPs,
jcoin 1.5.0 (explicit server ticks, dependency table by source, paused checks, 全服共通)."""
# ruff: noqa: I001
import asyncio
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import MODULES_SRC, build_core
from tests.test_mcserver_unbound_scope import settings
from app.modules.loader import discover, disabled
from module_jcoin import conditions as cond
from module_jcoin.health import report

import tests.test_web_roles_owner_social as social_tests


def server(sid, plugins, features=("jcoin",)):
    return {"serverId": sid, "displayName": sid.title(), "features": list(features),
            "integrations": {p: "1.0" for p in plugins}}


class HealthTest(unittest.TestCase):
    def known(self, *ids):
        return [{"serverId": i, "displayName": i.title()} for i in ids]

    def test_sources_and_states(self) -> None:
        rules = cond.parse("papi %player_level% >= 3\najlb statistic_time_played daily >= 10\n")
        services = {"minecraft": True, "social": True}
        connected = [server("survival", ["PlaceholderAPI", "ajLeaderboards"]), server("lobby", ["PlaceholderAPI"])]
        known = self.known("survival", "lobby", "creative")
        health = report({"enabled": 1}, rules, "", ("survival", "lobby"), connected, known, services)
        self.assertEqual(("partial", ["survival"]), (health["state"], health["ready"]))
        self.assertEqual(["plugin"], sorted({i["source"] for i in health["issues"]}))
        self.assertIn("没有安装 ajLeaderboards", health["issues"][0]["text"])
        table = {row["need"]: [s["ok"] for s in row["servers"]] for row in health["table"]}
        self.assertEqual({"PlaceholderAPI": [True, True], "ajLeaderboards": [True, False]}, table)
        none = report({"enabled": 1}, rules, "", (), connected, known, services)
        self.assertEqual(("noservers", "task"), (none["state"], none["issues"][0]["source"]))
        waiting = report({"enabled": 1}, rules, "", ("creative",), connected, known, services)
        self.assertEqual("waiting", waiting["state"])
        paused = report({"enabled": 1}, rules, "", ("lobby",), connected, known, services)
        self.assertEqual("paused", paused["state"])
        old = report({"enabled": 1}, rules, "", ("survival",), [server("survival", ["PlaceholderAPI", "ajLeaderboards"], ())],
                     known, services)
        self.assertEqual(("paused", "jcoin"), (old["state"], old["issues"][0]["source"]))
        team = report({"enabled": 1}, cond.parse("team contribute >= 5"), "", ("survival",), connected, known,
                      {"minecraft": True, "social": False})
        self.assertEqual(("paused", "代币模组"), (team["state"], team["issues"][0]["sourceName"]))
        broken = report({"enabled": 1}, None, "第 1 行：不认识", ("survival",), connected, known, services)
        self.assertEqual(("error", "任务设置"), (broken["state"], broken["issues"][0]["sourceName"]))


class DisabledModuleTest(unittest.TestCase):
    def test_dash_dash_modules_are_listed_not_loaded_and_fake_works(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            modules = root / "module"
            modules.mkdir()
            shutil.copytree(MODULES_SRC / "--fake", modules / "--fake")
            sources, problems = discover(modules)
            self.assertEqual(([], []), (sources, problems))
            self.assertEqual([("--fake", "fake", "1.1.0")], [(d["origin"], d["name"], d["version"]) for d in disabled(modules)])
            shutil.copytree(MODULES_SRC / "--fake", modules / "fake")      # enabled copy: no MCserver here
            core = build_core(settings(root), root, modules)
            self.assertEqual(["fake"], [m.source.name for m in core.modules])
            lines = core.module_summary_lines()
            self.assertTrue(any("未启用列表" in line for line in lines))
            self.assertTrue(any("--fake（fake 1.1.0）" in line for line in lines))
            from app.modapi import ModuleContext  # noqa: F401
            self.assertEqual("--fake", core.modules[0].context.disabled_modules()[0]["origin"])
            fake = core.services["minecraft"]
            self.assertEqual(["survival", "lobby"], [s["serverId"] for s in fake.servers()])
            self.assertFalse(next(s for s in fake.known_servers() if s["serverId"] == "creative")["online"])

            async def ask():
                auth = await fake.request("survival", "web.auth", {"player": "steve", "password": "pw-steve"})
                check = await fake.request("survival", "jcoin.check", {"placeholders": ["%player_level%"], "boards": []})
                with self.assertRaises(fake.RequestError):
                    await fake.request("lobby", "web.parkour", {"player": "steve"})
                with self.assertRaises(fake.RequestError):
                    await fake.request("creative", "web.player", {"player": "steve"})
                perf = await fake.request("survival", "web.perf", {})
                return auth, check, perf
            auth, check, perf = asyncio.run(ask())
            self.assertTrue(auth["valid"])
            self.assertIn("web_perf", fake.servers()[0]["features"])
            self.assertLessEqual(perf["tps"], 20)
            self.assertEqual("20", check["players"][0]["placeholders"]["%player_level%"])


class Split290Minecraft(social_tests.SocialMinecraft):
    """lobby has no ajLeaderboards; creative is registered but not connected."""

    def servers(self):
        result = super().servers()
        for s in result:
            s["integrations"] = {**s["integrations"], "ajLeaderboards": "2.11.0"} if s["serverId"] == "survival" \
                else {k: v for k, v in s["integrations"].items() if k != "ajLeaderboards"}
        return result

    def known_servers(self):
        return [{"serverId": s["serverId"], "displayName": s["displayName"], "online": True, "enabled": True,
                 "lastSeen": None} for s in self.servers()] + [
            {"serverId": "creative", "displayName": "创造服", "online": False, "enabled": True,
             "lastSeen": "2026-12-01T10:00:00+00:00"}]

    async def request(self, server_id, action, data, timeout=10):
        if action == "jcoin.check":
            self.requests.append((action, {**data, "server": server_id}))
            return {"operators": [], "events": [], "players": [
                {"name": "Steve", "placeholders": {p: "20" for p in data["placeholders"]},
                 "boards": {f"{b['board']}|{b['type']}": 99999 for b in data["boards"]}}]}
        return await super().request(server_id, action, data, timeout)


J = "/api/ext/jcoin/"


class Website290Test(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = Split290Minecraft

    def make(self, name, conditions, servers, enabled=1):
        return self.jcoin.store.save_task(None, {"tag_id": None, "name": name, "description": "", "period": "daily",
                                                 "reward": 1, "reward_hidden": 0, "conditions": conditions,
                                                 "enabled": enabled, "sort": 0, "servers": json.dumps(servers)}, "boss")

    async def test_ticks_tabs_pause_and_dependency_table(self) -> None:
        for task in self.jcoin.store.tasks():
            self.jcoin.store.delete_task(task["id"])
        self.make("没勾选", "papi %player_level% >= 3", [])
        self.make("全服", "papi %player_level% >= 3", ["survival", "lobby"])
        self.make("排行", "ajlb statistic_time_played daily >= 10", ["survival", "lobby"])
        self.make("只在大厅排行", "ajlb statistic_time_played daily >= 10", ["lobby"])
        self.make("等创造服", "papi %player_level% >= 3", ["creative"])
        result = await self.jcoin.check_all()
        self.assertEqual(["全服", "排行"], [c["task"] for c in result["completed"]])   # once a day, wherever
        boards = {r[1]["server"]: r[1]["boards"] for r in self.minecraft.requests if r[0] == "jcoin.check"}
        self.assertEqual([], boards["lobby"])                 # not asked where ajLeaderboards is missing
        steve = await self.as_player("steve", elevate=False)
        view = await self.api(steve, "GET", "/api/widget/jcoin_tasks")
        tasks = {t["name"]: t for t in view["tasks"]}
        self.assertEqual(["survival", "lobby"], [s["id"] for s in view["servers"]])
        self.assertTrue(tasks["全服"]["common"])
        self.assertEqual((False, ["survival"]), (tasks["排行"]["common"], tasks["排行"]["where"]))
        self.assertEqual(("noservers", "暂未开放", []), (tasks["没勾选"]["state"], tasks["没勾选"]["stateLabel"], tasks["没勾选"]["reasons"]))
        self.assertEqual(("waiting", "服务器未连接"), (tasks["等创造服"]["state"], tasks["等创造服"]["stateLabel"]))
        self.assertEqual(("paused", "暂停检测"), (tasks["只在大厅排行"]["state"], tasks["只在大厅排行"]["stateLabel"]))
        boss = await self.as_player("boss")
        view = await self.api(boss, "GET", "/api/widget/jcoin_tasks")
        reasons = next(t for t in view["tasks"] if t["name"] == "只在大厅排行")["reasons"]
        self.assertTrue(reasons and reasons[0].startswith("任务所需插件："), reasons)
        admin = await self.api(boss, "GET", "/api/widget/jcoin_admin")
        self.assertEqual("noservers", next(t for t in admin["tasks"] if t["name"] == "没勾选")["health"]["state"])
        check = await self.api(boss, "POST", J + "tasks/check", {"conditions": "parkour finish any 1\nteam contribute >= 1",
                                                                  "servers": ["survival"], "enabled": True})
        health = check["health"]
        self.assertEqual(["Parkour", "module_social"], [r["need"] for r in health["table"]])
        self.assertIn("任务所需插件", {i["sourceName"] for i in health["issues"]})
        saved = await self.api(boss, "POST", J + "tasks", {"name": "新任务", "period": "daily", "reward": 1, "enabled": True,
                                                          "conditions": "papi %player_level% >= 3", "servers": []})
        self.assertEqual("noservers", saved["health"]["state"])   # saved, but reported: enabled with no server ticked

    async def test_old_tasks_get_every_server_once(self) -> None:
        store = self.jcoin.store
        old = self.make("旧任务", "papi %player_level% >= 3", [])
        written = self.make("写了 server", "papi %player_level% >= 3\nserver lobby", [])
        store.set_setting("servers_explicit", False)
        self.jcoin._migrate_servers()
        self.assertEqual(["creative", "lobby", "survival"], json.loads(store.task(old)["servers"]))
        self.assertEqual(["lobby"], json.loads(store.task(written)["servers"]))
        store.set_task_servers(old, "[]")
        self.jcoin._migrate_servers()                       # once only: an empty tick list stays empty afterwards
        self.assertEqual([], json.loads(store.task(old)["servers"]))

    async def test_history_servers_only_for_ops(self) -> None:
        steve = await self.as_player("steve", elevate=False)
        self.assertNotIn("history", await self.api(steve, "GET", "/api/widget/server"))
        opal = await self.as_player("opal", elevate=False)
        data = await self.api(opal, "GET", "/api/widget/server")
        self.assertEqual([("creative", "2026-12-01T10:00:00+00:00")], [(h["id"], h["lastSeen"]) for h in data["history"]])


if __name__ == "__main__":
    unittest.main()
