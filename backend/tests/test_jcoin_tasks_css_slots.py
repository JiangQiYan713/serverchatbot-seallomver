"""2.0.0-alpha.2: CSS slots and built-in looks, widget dependencies, website
extensions and module_jcoin (coins, transfers with tax, tasks), Residence
claims under the map."""
# ruff: noqa: I001
import unittest
from datetime import datetime, UTC

import tests.support  # noqa: F401 - puts the module sources on sys.path (before module_mcwebsite)
from module_jcoin import conditions as cond
from module_jcoin.tasks import period_key, period_start

from tests.support import module
from tests.test_web_basics import FakeMinecraft, WebsiteTest


class ConditionTest(unittest.TestCase):
    def test_parse_and_progress(self) -> None:
        rules = cond.parse("papi %player_level% >= 15  # 等级\nstart 0\n")
        self.assertEqual(["%player_level%"], rules.placeholders())
        bar = cond.progress(rules, ["2"], False)
        self.assertEqual((2.0, 15.0), (bar["current"], bar["target"]))   # 2/15
        self.assertTrue(cond.holds(rules.conditions[0], "15"))
        self.assertFalse(cond.holds(rules.conditions[0], "%player_level%"))
        hidden = cond.parse("parkour best course1 <= 1:30\nprogress hidden")
        self.assertEqual(90000.0, hidden.conditions[0].values[0])
        self.assertEqual("%parkour_player_personal_best_course1_milliseconds%", hidden.conditions[0].placeholder)
        self.assertEqual({"current": 0, "target": 1, "start": 0, "hidden": True}, cond.progress(hidden, [100000], False))
        text = cond.parse("papi %player_world% == World_Nether\nserver survival lobby")
        self.assertTrue(cond.holds(text.conditions[0], "world_nether"))
        self.assertEqual(("survival", "lobby"), text.servers)
        ajlb = cond.parse("ajlb statistic_time_played daily >= 36000")
        self.assertEqual([("statistic_time_played", "daily")], ajlb.boards())
        self.assertTrue(cond.holds(cond.parse("papi %x% between 100 500").conditions[0], "1,234") is False)
        for bad in ("", "papi player_level >= 1", "papi %a% >= abc", "foo bar", "parkour best any <= 1:00",
                    "papi %a% >= 1\nprogress 3", "start soon\npapi %a% > 1"):
            with self.assertRaises(cond.ConditionError, msg=bad):
                cond.parse(bad)

    def test_periods(self) -> None:
        now = datetime(2026, 12, 8, 15, 30, tzinfo=UTC)   # a Tuesday
        self.assertEqual("2026-12-08", period_key("daily", now))
        self.assertEqual("2026-W50", period_key("weekly", now))
        self.assertEqual("2026-12", period_key("monthly", now))
        self.assertEqual("once", period_key("once", now))
        self.assertEqual(datetime(2026, 12, 7, tzinfo=UTC), period_start("weekly", now))
        self.assertEqual(datetime(2026, 12, 8, 12, tzinfo=UTC), period_start("hours:6", now))


class JcoinMinecraft(FakeMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.integrations = {**self.integrations, "Residence": "5.1.6.2"}
        self.level = "2"
        self.notified: list[dict] = []
        self.synced: list[dict] = []
        self.parkour: list[dict] = []

    def servers(self):
        servers = super().servers()
        servers[0]["features"] = [*servers[0]["features"], "jcoin"]
        return servers

    async def request(self, server_id, action, data, timeout=10):
        if action == "jcoin.check":
            self.requests.append((action, data))
            events, self.parkour = self.parkour, []
            return {"players": [{"name": "Steve", "placeholders": {p: self.level for p in data["placeholders"]},
                                 "boards": {}}], "events": events, "operators": ["opal"]}
        if action == "jcoin.sync":
            self.synced.append(data)
            return {"operators": ["opal"]}
        if action == "jcoin.notify":
            self.notified.append(data)
            return {"online": True}
        if action == "web.residences":
            self.requests.append((action, data))
            claims = [
                {"name": "公共农场", "owner": "Opal", "members": ["Steve"], "flags": ["build", "use"], "denied": ["tp"], "mine": False,
                 "member": True, "world": "world", "dimension": "normal", "min": {"x": 0, "y": 60, "z": 0},
                 "max": {"x": 63, "y": 80, "z": 31}},
                {"name": "steve_home", "owner": "Steve", "members": ["A", "B", "C"], "flags": [], "mine": True,
                 "member": False, "world": "world_nether", "dimension": "nether", "min": {"x": -10, "y": 30, "z": -10},
                 "max": {"x": 10, "y": 60, "z": 10}},
            ]
            return {"residences": claims, "total": 2}
        return await super().request(server_id, action, data, timeout)


class Website153Test(WebsiteTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = JcoinMinecraft
        JcoinMinecraft.__init__(self.minecraft)
        self.jcoin = module(self.core, "jcoin")
        await self.jcoin.start()

    # the inherited test lists exactly the built-in widgets
    test_login_states_roles_and_widget_permissions = None

    async def asyncTearDown(self) -> None:
        await self.jcoin.stop()
        await super().asyncTearDown()

    # ------------------------------------------------------------ website

    async def test_widgets_dependencies_and_extension_files(self) -> None:
        await self.login("steve", "pw-steve")
        _, me, _ = await self.call("GET", "/api/me")
        ids = {w["id"]: w for w in me["widgets"]}
        self.assertIn("jcoin_coins", ids)
        self.assertEqual("/ext/jcoin/jcoin.js", ids["jcoin_tasks"]["script"])
        self.assertNotIn("jcoin_admin", ids)
        self.assertNotIn("dependencies", ids["css"])        # only OPs see dependencies
        status, script, headers = await self.call("GET", "/ext/jcoin/jcoin.js")
        self.assertEqual(200, status)
        self.assertIn("RENDERERS", script)
        self.assertEqual(404, (await self.call("GET", "/ext/jcoin/../module.py"))[0])
        self.assertEqual(403, (await self.call("PUT", "/api/ext/jcoin/settings", {"coin": "x", "taxPercent": 1}))[0])
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)
            _, me, _ = await self.call("GET", "/api/me", session=other)
            ids = {w["id"]: w for w in me["widgets"]}
            self.assertEqual({"modules": ["MCwebsite"], "plugins": [], "optional": []}, ids["css"]["dependencies"])
            self.assertEqual(["MatrixChatBridge", "SkinsRestorer"], ids["skin"]["dependencies"]["plugins"])
            self.assertEqual(["MCwebsite", "jcoin"], ids["jcoin_admin"]["dependencies"]["modules"])
        finally:
            await other.close()

    async def test_layout_keeps_widgets_of_unloaded_modules(self) -> None:
        await self.login("steve", "pw-steve")
        layout = {"tabs": [{"id": "home", "name": "首页", "widgets": [
            {"id": "jcoin_coins", "x": 0, "y": 0, "w": 4, "h": 5}, {"id": "css", "x": 4, "y": 0, "w": 5, "h": 5}]}]}
        await self.call("PUT", "/api/settings", {"layout": layout})
        website = self.core.services["website"]
        website.unregister(self.jcoin.web)
        _, me, _ = await self.call("GET", "/api/me")
        self.assertNotIn("jcoin_coins", [w["id"] for w in me["widgets"]])
        # the page saves without the widget it does not know: its place is kept
        await self.call("PUT", "/api/settings", {"layout": {"tabs": [{"id": "home", "name": "首页", "widgets": [
            {"id": "css", "x": 4, "y": 0, "w": 5, "h": 5}]}]}})
        website.register(self.jcoin.web)
        _, me, _ = await self.call("GET", "/api/me")
        placed = [w["id"] for w in me["settings"]["layout"]["tabs"][0]["widgets"]]
        self.assertIn("jcoin_coins", placed)

    async def test_css_migration_builtins_gap_and_pending_limit(self) -> None:
        store = self.web.store
        store.save_css("steve", ":root{--accent:#111}")
        store.save_settings("steve", {"theme": "dark", "css": "private"})
        await self.login("steve", "pw-steve")
        _, state, _ = await self.call("GET", "/api/css/slots")
        self.assertEqual(1, state["active"])
        self.assertEqual("我的 CSS", state["slots"][0]["title"])
        self.assertTrue(state["slots"][0]["css"].startswith("/* 深色"))   # the old theme sits under it
        self.assertTrue(state["slots"][1]["empty"])
        _, lib, _ = await self.call("GET", "/api/css/library")
        self.assertEqual(["跟随系统", "浅色", "深色", "草地", "海洋", "纸张", "高对比", "下界", "末地"],
                         [e["name"] for e in lib["entries"] if e["builtin"]])
        _, state, _ = await self.call("POST", "/api/css/slots/2/load", {"from": "builtin:light"})
        self.assertEqual("内置 · 浅色", state["slots"][1]["sourceName"])
        self.assertEqual(400, (await self.call("POST", "/api/css/slots/2/load", {"from": "builtin:pink"}))[0])
        _, text, _ = await self.call("GET", "/api/css/builtin/dark.css")
        self.assertIn("color-scheme: dark", text)
        # the global gap moved here; a stale page saving its layout does not put it back
        await self.call("PUT", "/api/css/gap", {"gap": False})
        _, me, _ = await self.call("GET", "/api/me")
        stale = me["settings"]
        stale["layout"]["gap"] = True
        stale["css"] = "slot:3"
        _, saved, _ = await self.call("PUT", "/api/settings", stale)
        self.assertFalse(saved["settings"]["layout"]["gap"])
        self.assertEqual("slot:1", saved["settings"]["css"])
        # unlimited uploads, at most max_pending_per_player waiting
        for n in range(self.web.options.css_pending_per_player):
            await self.call("PUT", "/api/css/slots/3", {"css": f"a{{order:{n}}}"})
            status, result, _ = await self.call("POST", "/api/css/slots/3/publish", {"name": f"草稿{n}", "category": "other"})
            self.assertEqual(200, status, result)
        status, result, _ = await self.call("POST", "/api/css/slots/3/publish", {"name": "再一份", "category": "other"})
        self.assertEqual(409, status)
        self.assertIn("等待审核", result["error"])

    async def test_residences_under_the_map(self) -> None:
        self.minecraft.integrations = {**self.minecraft.integrations, "dynmap": "3.7"}
        await self.login("steve", "pw-steve")
        status, data, _ = await self.call("GET", "/api/map/residences?server=survival")
        self.assertEqual(200, status, data)
        self.assertEqual(["steve_home", "公共农场"], [c["name"] for c in data["residences"]])   # mine first
        self.assertFalse(data["all"])
        # 2.12.0-beta.3 plugins also send the flags set to false (red in the game); older ones do not
        self.assertEqual((["build", "use"], ["tp"]), (data["residences"][1]["flags"], data["residences"][1]["denied"]))
        self.assertEqual([], data["residences"][0]["denied"])
        self.assertEqual({"player": "Steve", "all": False}, self.minecraft.requests[-1][1])
        self.assertEqual(404, (await self.call("GET", "/api/map/residences?server=nope"))[0])
        other = self.client()
        try:
            await self.login("opal", "pw-opal", session=other)
            _, data, _ = await self.call("GET", "/api/map/residences?server=survival", session=other)
            self.assertTrue(data["all"])
            self.assertTrue(self.minecraft.requests[-1][1]["all"])
        finally:
            await other.close()

    # ------------------------------------------------------------ jcoin

    async def test_balances_transfer_tax_and_account_line(self) -> None:
        admin = self.client()
        try:
            await self.login("opal", "pw-opal", session=admin)
            status, result, _ = await self.call("PUT", "/api/ext/jcoin/settings", {"coin": "金币", "taxPercent": 10},
                                                session=admin)
            self.assertEqual(200, status, result)
            _, result, _ = await self.call("PUT", "/api/ext/jcoin/balance", {"name": "steve", "value": 100}, session=admin)
            self.assertEqual(100, result["balance"])
            self.assertEqual(409, (await self.call("PUT", "/api/ext/jcoin/balance",
                                                   {"name": "steve", "value": 2147483648}, session=admin))[0])
            self.assertEqual(409, (await self.call("PUT", "/api/ext/jcoin/balance",
                                                   {"name": "steve", "delta": 2147483647}, session=admin))[0])
            _, audit, _ = await self.call("GET", "/api/widget/audit", session=admin)
            self.assertIn("jcoin.balance", [e["action"] for e in audit["entries"]])
        finally:
            await admin.close()
        await self.login("steve", "pw-steve")
        status, result, _ = await self.call("POST", "/api/ext/jcoin/transfer", {"to": "opal", "amount": 15})
        self.assertEqual(200, status, result)
        self.assertEqual((85, 1, 14), (result["balance"], result["tax"], result["received"]))
        self.assertEqual(409, (await self.call("POST", "/api/ext/jcoin/transfer", {"to": "opal", "amount": 86}))[0])
        self.assertEqual(404, (await self.call("POST", "/api/ext/jcoin/transfer", {"to": "nobody", "amount": 1}))[0])
        self.assertEqual(400, (await self.call("POST", "/api/ext/jcoin/transfer", {"to": "steve", "amount": 1}))[0])
        self.assertEqual(400, (await self.call("POST", "/api/ext/jcoin/transfer", {"to": "opal", "amount": -5}))[0])
        _, coins, _ = await self.call("GET", "/api/widget/jcoin_coins")
        self.assertEqual((85, "金币", 1), (coins["balance"], coins["coin"], coins["rank"]))   # opal is an OP: not ranked
        self.assertEqual(["Steve"], [p["name"] for p in coins["top"]])
        _, account, _ = await self.call("GET", "/api/widget/account")
        self.assertIn({"label": "代币余额", "value": "85 金币"}, account["extra"])
        await self.jcoin.sync_all(force=True)
        synced = self.minecraft.synced[-1]
        self.assertEqual("金币", synced["coin"])
        self.assertEqual(["Steve", 85, 1], synced["players"]["steve"])
        self.assertEqual(0, synced["players"]["opal"][2])

    async def test_tasks_progress_completion_and_history(self) -> None:
        admin = self.client()
        try:
            await self.login("opal", "pw-opal", session=admin)
            _, view, _ = await self.call("GET", "/api/widget/jcoin_admin", session=admin)
            self.assertEqual(7, len(view["tasks"]))   # 6 examples + the 1.3 limited-time one
            self.assertFalse(any(t["enabled"] for t in view["tasks"]))   # examples start disabled
            level = next(t for t in view["tasks"] if t["name"] == "等级达到 15 级")
            hidden = next(t for t in view["tasks"] if t["name"] == "一天死亡 10 次")   # -5, hidden, start period
            for task in (level, hidden):
                status, result, _ = await self.call("PUT", f"/api/ext/jcoin/tasks/{task['id']}", {**task, "enabled": True},
                                                    session=admin)
                self.assertEqual(200, status, result)
            status, result, _ = await self.call("POST", "/api/ext/jcoin/tasks", {
                "name": "坏任务", "period": "daily", "reward": 1, "conditions": "foo", "enabled": True}, session=admin)
            self.assertEqual(400, status)
            _, check, _ = await self.call("POST", "/api/ext/jcoin/validate", {"conditions": "papi %a% >= 3"}, session=admin)
            self.assertTrue(check["ok"])
            # tags: rename a tag that has tasks, cannot delete it
            tag = level["tag"]
            self.assertEqual(200, (await self.call("PATCH", f"/api/ext/jcoin/tags/{tag}", {"name": "成长之路"}, session=admin))[0])
            self.assertEqual(409, (await self.call("DELETE", f"/api/ext/jcoin/tags/{tag}", session=admin))[0])
            _, made, _ = await self.call("POST", "/api/ext/jcoin/tags", {"name": "子标签", "parent": tag}, session=admin)
            self.assertEqual(409, (await self.call("POST", "/api/ext/jcoin/tags", {"name": "子标签", "parent": tag},
                                                   session=admin))[0])
            self.assertEqual(200, (await self.call("DELETE", f"/api/ext/jcoin/tags/{made['id']}", session=admin))[0])

            await self.jcoin.check_all()   # level 2: not done, progress 2/15
            await self.login("steve", "pw-steve")
            _, tasks, _ = await self.call("GET", "/api/widget/jcoin_tasks")
            mine = next(t for t in tasks["tasks"] if t["name"] == "等级达到 15 级")
            self.assertEqual((2, 15), (mine["progress"]["current"], mine["progress"]["target"]))
            self.assertEqual("成长之路", mine["tagPath"])
            self.assertIsNone(next(t for t in tasks["tasks"] if t["rewardHidden"])["reward"])   # hidden from players
            self.minecraft.level = "15"
            result = await self.jcoin.check_all()
            # deaths went from 2 (the first value of the day) to 15: +13 >= 10
            self.assertEqual(["等级达到 15 级", "一天死亡 10 次"], [c["task"] for c in result["completed"]])
            self.assertEqual(45, self.jcoin.store.balance("steve"))
            self.assertIn("等级达到 15 级", self.minecraft.notified[0]["message"])
            self.assertEqual([], (await self.jcoin.check_all())["completed"])   # once only
            _, tasks, _ = await self.call("GET", "/api/widget/jcoin_tasks")
            self.assertTrue(next(t for t in tasks["tasks"] if t["name"] == "等级达到 15 级")["done"])
            self.assertEqual({"等级达到 15 级", "一天死亡 10 次"}, {h["task"] for h in tasks["history"]})
            self.assertEqual(403, (await self.call("GET", "/api/ext/jcoin/tasks?player=opal"))[0])
            _, history, _ = await self.call("GET", "/api/ext/jcoin/tasks?player=steve", session=admin)
            self.assertEqual(2, len(history["history"]))
        finally:
            await admin.close()

    async def test_parkour_finish_and_negative_hidden_reward(self) -> None:
        store = self.jcoin.store
        task_id = store.save_task(None, {"tag_id": None, "name": "跑两次", "description": "", "period": "daily",
                                         "reward": -3, "reward_hidden": 1, "conditions": "parkour finish course1 2",
                                         "enabled": 1, "sort": 0, "servers": '["survival"]'}, "opal")
        self.minecraft.integrations["Parkour"] = "7.2.8"   # jcoin 1.5.0: checked only where Parkour is installed
        now_ms = datetime.now().timestamp() * 1000
        self.minecraft.parkour = [{"player": "Steve", "course": "course1", "timeMs": 61000, "at": now_ms}]
        self.assertEqual([], (await self.jcoin.check_all())["completed"])
        self.minecraft.parkour = [{"player": "Steve", "course": "Course1", "timeMs": 59000, "at": now_ms}]
        result = await self.jcoin.check_all()
        self.assertEqual(["跑两次"], [c["task"] for c in result["completed"]])
        self.assertEqual(-3, store.balance("steve"))
        self.assertIn("扣除 3", self.minecraft.notified[-1]["message"])
        self.assertTrue(store.completed(task_id, "steve", store.completions("steve")[0]["period_key"]))


if __name__ == "__main__":
    unittest.main()
