"""2.3.0: registration from the website, per-task servers / reward commands /
limited-time tasks, birthdays of the last days and their privacy, the
conversation with oneself and pinned conversations, paid and throttled downloads."""
# ruff: noqa: I001
import asyncio
import time
import unittest
from datetime import date, timedelta

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_jcoin.tasks import DatesError, active_window, parse_commands, parse_dates, period_key

import tests.test_web_roles_owner_social as social_tests

S = "/api/ext/social/"
J = "/api/ext/jcoin/"


class PureTest(unittest.TestCase):
    def test_limited_dates(self) -> None:
        self.assertEqual((date(2026, 12, 31), date(2027, 1, 2)), active_window("12-31~01-02", date(2027, 1, 1)))
        self.assertIsNone(active_window("12-31~01-02", date(2026, 12, 30)))
        self.assertEqual((date(2026, 12, 25),) * 2, active_window("2026-12-01, 12-25", date(2026, 12, 25)))
        for bad in ("2026-13-01", "12-25~2026-12-26", "2026-12-26~2026-12-25", "hello"):
            with self.assertRaises(DatesError):
                parse_dates(bad)
        from datetime import datetime
        window = active_window("12-24~12-26", date(2026, 12, 25))
        self.assertEqual("once@2026-12-24", period_key("once", datetime(2026, 12, 25), window))

    def test_reward_commands(self) -> None:
        self.assertEqual([{"delay": 0.0, "command": "say hi"}, {"delay": 2.0, "command": "give {player} cake"}],
                         parse_commands("# 注释\n/say hi\nwait 2\ngive {player} cake"))


class RegisterMinecraft(social_tests.SocialMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.registered: list[dict] = []
        self.commands: list[tuple[str, dict]] = []
        self.on: dict[str, set[str]] = {"survival": set(), "lobby": set()}
        self.features_extra = ["web_register", "jcoin_commands"]

    def servers(self):
        servers = super().servers()
        for server in servers:
            server["features"] = [*server["features"], *self.features_extra]
        return servers

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.register.rules":
            return {"enabled": True, "reason": "", "secondArg": "CONFIRMATION", "minName": 3, "maxName": 16,
                    "minPassword": 5, "maxPassword": 30, "maxPerIp": 1}
        if action == "web.register":
            if data["player"].casefold() in self.passwords:
                return {"registered": False, "reason": "taken", "message": "这个游戏名已经注册过了，请直接登录"}
            if any(r["ip"] == data["ip"] for r in self.registered):
                return {"registered": False, "reason": "ip_limit", "message": "你的 IP 已经注册了 1 个账号，达到服务器上限（1）"}
            self.registered.append(data)
            self.passwords[data["player"].casefold()] = data["password"]
            return {"registered": True, "name": data["player"]}
        if action == "jcoin.check":
            return {"operators": [], "events": [],
                    "players": [{"name": n, "placeholders": {"%player_level%": "20"}, "boards": {}}
                                for n in sorted(self.on.get(server_id, ()))]}
        if action == "jcoin.commands":
            online = data["player"] in self.on.get(server_id, set())
            if data.get("online") and not online:
                return {"online": False, "ran": 0}
            self.commands.append((server_id, data))
            return {"online": online, "ran": len(data["commands"])}
        return await super().request(server_id, action, data, timeout)


class Website230Test(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        minecraft = RegisterMinecraft()
        self.minecraft = minecraft
        self.core.services["minecraft"] = minecraft

    # ------------------------------------------------------------ registration

    async def test_registration_needs_the_quiz_and_obeys_authme(self) -> None:
        guest = self.client()
        self.sessions.append(guest)
        info = (await self.call("GET", "/api/register", session=guest))[1]
        self.assertTrue(info["enabled"])
        self.assertEqual("/reg <密码> <再输一次密码>", info["commands"]["register"])
        answers = {q["id"]: q["answer"] for q in info["questions"]}
        body = {"name": "Newbie", "password": "secret-1", "confirm": "secret-1"}
        status, data, _ = await self.call("POST", "/api/register", {**body, "answers": {**answers, "login": "register"}},
                                          session=guest)
        self.assertEqual((400, "还有命令题没答对，请先看一遍上面的说明"), (status, data["error"]))
        status, data, _ = await self.call("POST", "/api/register", {**body, "confirm": "other", "answers": answers},
                                          session=guest)
        self.assertEqual((400, "两次输入的密码不一致"), (status, data["error"]))
        status, data, _ = await self.call("POST", "/api/register", {**body, "answers": answers}, session=guest)
        self.assertEqual((200, "Newbie"), (status, data["name"]))
        self.assertTrue(self.minecraft.registered[0]["ip"])          # the visitor's IP goes to AuthMe's limit
        status, data, _ = await self.call("POST", "/api/register", {**body, "name": "Second", "answers": answers},
                                          session=guest)
        self.assertEqual(409, status)                                 # maxRegPerIp
        status, data, _ = await self.call("POST", "/api/register", {**body, "name": "steve", "answers": answers},
                                          session=guest)
        self.assertEqual((409, "这个游戏名已经注册过了，请直接登录"), (status, data["error"]))
        audit = self.web.store.audit_entries(action="account.register")
        self.assertEqual([False, False, True], sorted(bool(e["ok"]) for e in audit))   # quiz / confirm errors never reach AuthMe
        status, _, _ = await self.login("Newbie", "secret-1", session=self.client())
        self.assertEqual(200, status)
        self.minecraft.features_extra = []                            # an old plugin
        self.assertEqual(503, (await self.call("GET", "/api/register", session=guest))[0])

    # ------------------------------------------------------------ tasks

    async def test_task_servers_commands_and_limited_dates(self) -> None:
        boss = await self.as_player("boss")
        made = await self.api(boss, "POST", J + "tasks", {
            "name": "到 15 级", "period": "once", "reward": 5, "enabled": True,
            "conditions": "papi %player_level% >= 15\n", "servers": ["lobby"],
            "commands": "scoreboard players add {player} points 1\nwait 1\ntellraw {player} %player_level% {task}",
            "commandServer": "survival", "commandOnline": True})
        yesterday = (date.today() - timedelta(days=1)).strftime("%m-%d")
        await self.api(boss, "POST", J + "tasks", {
            "name": "昨天的节日", "period": "once", "reward": 5, "enabled": True,
            "conditions": "papi %player_level% >= 15\n", "dates": yesterday})
        await self.api(boss, "POST", J + "tasks", {"name": "x", "period": "once", "reward": 1, "conditions": "",
                                                    "dates": "2026-02-30"}, expect=400)
        await self.api(boss, "POST", J + "tasks", {"name": "x", "period": "once", "reward": 1, "conditions": "",
                                                    "commands": "wait"}, expect=400)
        self.minecraft.on = {"survival": {"Steve"}, "lobby": set()}
        result = await self.jcoin.check_all()
        self.assertEqual([], result["completed"])                    # only checked on lobby
        self.minecraft.on = {"survival": set(), "lobby": {"Steve"}}
        result = await self.jcoin.check_all()
        self.assertEqual(["到 15 级"], [c["task"] for c in result["completed"]])   # not the closed festival task
        self.assertEqual([], self.minecraft.commands)                # Steve is not on survival: kept
        pending = self.jcoin.store.pending()
        self.assertEqual(("Steve", "survival"), (pending[0]["name"], pending[0]["server"]))
        self.minecraft.on = {"survival": {"Steve"}, "lobby": set()}
        await self.jcoin.check_all()
        server, sent = self.minecraft.commands[0]
        self.assertEqual("survival", server)
        self.assertEqual(["scoreboard players add Steve points 1", "tellraw Steve %player_level% 到 15 级"],
                         [c["command"] for c in sent["commands"]])
        self.assertEqual([0.0, 1.0], [c["delay"] for c in sent["commands"]])
        self.assertEqual([], self.jcoin.store.pending())
        steve = await self.as_player("steve")
        tasks = (await self.api(steve, "GET", "/api/widget/jcoin_tasks"))["tasks"]
        names = [t["name"] for t in tasks]
        self.assertIn("到 15 级", names)
        self.assertNotIn("昨天的节日", names)
        self.assertEqual(["登录服"], next(t for t in tasks if t["name"] == "到 15 级")["servers"])
        admin = await self.api(boss, "GET", "/api/widget/jcoin_admin")
        task = next(t for t in admin["tasks"] if t["id"] == made["id"])
        self.assertEqual((["lobby"], "survival", True), (task["servers"], task["commandServer"], task["commandOnline"]))
        # toggling keeps the new fields (the page sends the whole task back)
        await self.api(boss, "PUT", J + f"tasks/{made['id']}", {**task, "enabled": False})
        task = next(t for t in (await self.api(boss, "GET", "/api/widget/jcoin_admin"))["tasks"] if t["id"] == made["id"])
        self.assertEqual(["lobby"], task["servers"])
        self.assertIn("scoreboard", task["commands"])

    # ------------------------------------------------------------ birthdays and privacy

    async def test_recent_birthdays_follow_the_privacy_setting(self) -> None:
        alex, steve = await self.as_player("Alex"), await self.as_player("steve")
        past = date.today() - timedelta(days=3)
        __import__("tests.support", fromlist=["module"]).module(self.core, "birthday").store.set_birthday("Alex", past.month, past.day, True)
        coming = (await self.api(steve, "GET", "/api/widget/birthday"))["coming"]
        self.assertEqual([("Alex", -3)], [(c["name"], c["inDays"]) for c in coming])
        privacy = await self.api(alex, "GET", S + "privacy")
        self.assertEqual("everyone", privacy["values"]["birthday"])           # follows the old public switch
        self.assertEqual(["self", "following", "everyone"], [c["id"] for c in privacy["choices"]["follow"]])
        self.assertEqual(["self", "friends"], [c["id"] for c in privacy["choices"]["dm"]])
        for key in ("profile_view", "profile_reuse", "birthday"):      # no "everyone except followers / people I follow"
            self.assertEqual(["self", "friends", "following", "everyone"], [c["id"] for c in privacy["choices"][key]])
        await self.api(alex, "PUT", S + "privacy", {"birthday": "no_fans"}, expect=400)
        await self.api(alex, "PUT", S + "privacy", {"birthday": "friends"})
        self.assertEqual([], (await self.api(steve, "GET", "/api/widget/birthday"))["coming"])
        await self.api(alex, "PUT", S + "privacy", {"follow": "everyone"})
        await self.api(steve, "PUT", S + "privacy", {"follow": "everyone"})
        await self.api(steve, "POST", S + "follow", {"name": "Alex"})
        await self.api(alex, "POST", S + "follow", {"name": "steve"})
        self.assertEqual(1, len((await self.api(steve, "GET", "/api/widget/birthday"))["coming"]))
        await self.api(alex, "PUT", S + "privacy", {"dm": "everyone"}, expect=400)
        # old 1.1 values are read as the closest new one
        self.social.store.db.execute("UPDATE privacy SET follow = 'no_fans', dm = 'everyone' WHERE name_key = 'alex'")
        self.assertEqual(("everyone", "friends"), tuple(self.social.store.privacy("Alex")[k] for k in ("follow", "dm")))
        self.social.store.db.execute("UPDATE privacy SET profile_view = 'no_fans', birthday = 'no_following' WHERE name_key = 'alex'")
        self.assertEqual(("self", "self"), tuple(self.social.store.privacy("Alex")[k] for k in ("profile_view", "birthday")))
        await self.api(alex, "PUT", S + "privacy", {"birthday": "following"})      # people Alex follows: steve
        self.assertEqual(1, len((await self.api(steve, "GET", "/api/widget/birthday"))["coming"]))
        await self.api(alex, "DELETE", S + "follow/steve")
        self.assertEqual([], (await self.api(steve, "GET", "/api/widget/birthday"))["coming"])

    # ------------------------------------------------------------ private messages

    async def test_conversation_with_oneself_and_pins(self) -> None:
        alex = await self.as_player("Alex")
        dms = await self.api(alex, "GET", S + "dms")
        self.assertEqual([("Alex", True)], [(c["name"], c["self"]) for c in dms["conversations"]])
        channel = (await self.api(alex, "POST", S + "dm/Alex"))["channel"]
        self.assertEqual("我的备忘（发给自己）", channel["title"])
        await self.api(alex, "POST", S + f"channel/{channel['id']}/messages", {"html": "记一下"})
        await asyncio.sleep(0.05)
        self.assertEqual([], self.minecraft.told)                    # not sent into the game
        self.jcoin.store.admin_change("Alex", "test", value=50)
        sent = await self.api(alex, "POST", S + f"channel/{channel['id']}/redpacket", {"count": 1, "total": 10, "mode": "even"})
        await self.api(alex, "POST", S + f"redpacket/{sent['packet']}/claim", expect=409)
        # pins: pinned first, each group by the newest message
        steve = await self.as_player("steve")
        for player in (alex, steve):
            await self.api(player, "PUT", S + "privacy", {"follow": "everyone", "dm": "friends"})
        await self.api(alex, "POST", S + "follow", {"name": "steve"})
        await self.api(steve, "POST", S + "follow", {"name": "Alex"})
        names = [c["name"] for c in (await self.api(alex, "GET", S + "dms"))["conversations"]]
        self.assertEqual(["Alex", "Steve"], names)                   # Alex's own has messages
        pinned = await self.api(alex, "PUT", S + "dm/Steve/pin", {"pinned": True})
        self.assertEqual([("Steve", True), ("Alex", False)], [(c["name"], c["pinned"]) for c in pinned["conversations"]])
        unpinned = await self.api(alex, "PUT", S + "dm/Steve/pin", {"pinned": False})
        self.assertEqual("Alex", unpinned["conversations"][0]["name"])

    # ------------------------------------------------------------ paid, throttled downloads

    async def test_paid_and_throttled_downloads(self) -> None:
        boss, steve = await self.as_player("boss"), await self.as_player("steve")
        folder = self.web.app.share_root / "工具"
        folder.mkdir(parents=True, exist_ok=True)
        content = bytes(range(256)) * (10 * 1024)                   # 2.5 MB
        (folder / "big.zip").write_bytes(content)
        import hashlib
        tag = self.web.store.ensure_tag_path(["工具"], "boss")
        file_id = self.web.store.add_share_file(tag_id=tag, title="大文件", description="d", version="", filename="big.zip",
                                                ext="zip", size=len(content), sha256=hashlib.sha256(content).hexdigest(),
                                                stored="工具/big.zip", uploader="boss")
        await self.api(steve, "PUT", "/api/share/settings", {"coinsPerMb": 1}, expect=403)
        await self.api(boss, "PUT", "/api/share/settings", {"coinsPerMb": 1.2, "throttleAfterMb": 1, "throttleMbps": 4})
        listing = await self.api(steve, "GET", "/api/share")
        entry = listing["files"][0]
        self.assertEqual((3, False, hashlib.sha256(content).hexdigest()), (entry["price"], entry["paid"], entry["sha256"]))
        self.assertEqual(0, (await self.api(boss, "GET", "/api/share"))["files"][0]["price"])   # managers: free
        url = f"/api/share/files/{file_id}/download"
        self.assertEqual(402, (await self.call("GET", url, session=steve))[0])
        await self.api(steve, "POST", f"/api/share/files/{file_id}/buy", expect=402)          # no coins yet
        self.jcoin.store.admin_change("Steve", "test", value=10)
        bought = await self.api(steve, "POST", f"/api/share/files/{file_id}/buy")
        self.assertEqual((3, 7), (bought["charged"], self.jcoin.store.balance("Steve")))
        again = await self.api(steve, "POST", f"/api/share/files/{file_id}/buy")
        self.assertEqual(0, again["charged"])                         # within 24 hours
        started = time.monotonic()
        async with steve.get(self.base + url, headers={"X-Requested-With": "mcweb"}) as response:
            body = await response.read()
        self.assertEqual((200, content), (response.status, body))
        self.assertGreater(time.monotonic() - started, 0.3)           # 1.5 MB past 1 MB at 4 MB/s
        async with steve.get(self.base + url, headers={"Range": "bytes=2000000-"}) as response:
            self.assertEqual((206, content[2000000:]), (response.status, await response.read()))
