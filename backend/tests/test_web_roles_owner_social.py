"""2.1.0: per-server OP rights, owner elevation tokens, website-wide management
(owner by default), the 会话管理 widget, and module_social."""
# ruff: noqa: I001
import asyncio
import io
import random
import time
import unittest
from dataclasses import replace

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_social.redpackets import split
from module_social.teams import member_cap, parse_condition, vice_cap

from tests.support import module
import tests.test_web_basics as base


class PureTest(unittest.TestCase):
    def test_red_packet_split(self) -> None:
        self.assertEqual([10] * 10, split(100, 10, "even", 0))
        for seed in range(30):
            shares = split(1000, 7, "random", 80, random.Random(seed))
            self.assertEqual((1000, 7), (sum(shares), len(shares)))
            self.assertGreaterEqual(min(shares), 1)
        self.assertEqual([1] * 5, sorted(split(5, 5, "random", 3)))
        with self.assertRaises(ValueError):
            split(3, 5, "even", 0)

    def test_team_sizes_and_conditions(self) -> None:
        self.assertEqual((2, 15), (vice_cap(1), member_cap(1)))
        self.assertEqual((3, 35), (vice_cap(5), member_cap(5)))
        self.assertEqual([("papi", "%player_level%", ">=", 10.0, "lobby"), ("jcoin", "", ">", 5.0, "")],
                         parse_condition("papi %player_level% >= 10 server=lobby\n# 注释\njcoin > 5"))
        with self.assertRaises(ValueError):
            parse_condition("level >= 10")


class SocialMinecraft(base.FakeMinecraft):
    """Two servers: survival (Steve, Opal are OPs there... see ops_on) and lobby."""

    def __init__(self) -> None:
        super().__init__()
        self.ops_on = {"survival": {"opal", "boss"}, "lobby": {"boss"}}
        self.said: list[tuple[str, dict]] = []
        self.told: list[tuple[str, dict]] = []
        self.online = set()

    def servers(self):
        base = {"pluginVersion": "2.1.0-alpha.1", "platform": "Paper",
                "features": ["bridge_policy", "module_request", "jcoin", "social"], "integrations": self.integrations}
        return [{"serverId": "survival", "displayName": "生存服", **base},
                {"serverId": "lobby", "displayName": "登录服", **base}]

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.player":
            result = await super().request(server_id, action, data, timeout)
            result["op"] = str(data.get("player", "")).casefold() in self.ops_on.get(server_id, set())
            if "placeholders" in data:
                result["placeholders"] = {k: "12" for k in data["placeholders"]}
            return result
        if action == "web.overview":
            return {"players": [{"name": f"P-{server_id}", "op": False, "world": "world", "pingMs": 1}],
                    "onlineCount": 1, "maxPlayers": 20, "minecraftVersion": "1.21.4", "tps": 20.0}
        if action == "social.say":
            self.said.append((server_id, data))
            return {"players": 1}
        if action == "social.tell":
            self.told.append((server_id, data))
            return {"delivered": server_id == "lobby" and data["to"].casefold() in self.online}
        if action == "social.enable":
            return {"online": []}
        if action in ("jcoin.sync", "jcoin.check"):
            return {"operators": [], "players": [], "events": []}
        return await super().request(server_id, action, data, timeout)


class Website210Test(unittest.IsolatedAsyncioTestCase):
    client = base.WebsiteTest.client
    call = base.WebsiteTest.call
    login = base.WebsiteTest.login

    async def asyncSetUp(self) -> None:
        await base.WebsiteTest.asyncSetUp(self)
        await self.web.stop()   # again with the default management (owner only) and two servers
        self.minecraft = SocialMinecraft()
        self.core.services["minecraft"] = self.minecraft
        self.web.options = replace(self.web.options, management={})
        await self.web.start()
        self.jcoin = module(self.core, "jcoin")
        await self.jcoin.start()
        self.social = module(self.core, "social")
        await self.social.start()
        self.sessions = []

    async def asyncTearDown(self) -> None:
        for session in self.sessions:
            await session.close()
        await self.social.stop()
        await self.jcoin.stop()
        await base.WebsiteTest.asyncTearDown(self)

    async def as_player(self, name, elevate=True):
        session = self.client()
        self.sessions.append(session)
        self.minecraft.passwords.setdefault(name.casefold(), "pw-" + name.casefold())
        status, body, _ = await self.login(name, self.minecraft.passwords[name.casefold()], session=session, elevate=elevate)
        self.assertEqual(200, status, body)
        return session

    async def api(self, session, method, path, body=None, expect=200):
        status, data, _ = await self.call(method, path, body, session=session)
        self.assertEqual(expect, status, f"{method} {path}: {data}")
        return data

    # ------------------------------------------------------------ roles

    async def test_owner_tokens_are_single_use_and_ids_are_managed_from_the_console(self) -> None:
        boss = await self.as_player("boss", elevate=False)
        me = await self.api(boss, "GET", "/api/me")
        self.assertEqual(("op", True), (me["role"], me["ownerId"]))     # OP of both servers, not yet owner
        self.assertNotIn("site", [w["id"] for w in me["widgets"]])
        self.assertIn("sessions", [w["id"] for w in me["widgets"]])
        await self.api(boss, "POST", "/api/owner/elevate", {"token": "owner-wrong"}, expect=400)
        await self.web._owner_console("token get")
        tokens = self.web.store.owner_tokens()
        self.assertEqual(1, len(tokens))
        token, _ = self.web.store.create_owner_token()
        await self.api(boss, "POST", "/api/owner/elevate", {"token": token})
        me = await self.api(boss, "GET", "/api/me")
        self.assertEqual("owner", me["role"])
        self.assertIn("site", [w["id"] for w in me["widgets"]])
        other = await self.as_player("boss", elevate=False)
        await self.api(other, "POST", "/api/owner/elevate", {"token": token}, expect=400)   # used already
        # a player who is not an owner ID cannot use a token
        steve = await self.as_player("steve")
        fresh, _ = self.web.store.create_owner_token()
        await self.api(steve, "POST", "/api/owner/elevate", {"token": fresh}, expect=403)
        # expired tokens are gone
        with self.web.store._connection:
            self.web.store._connection.execute("UPDATE owner_tokens SET expires = 1")
        self.assertEqual([], self.web.store.owner_tokens())
        # removing the owner ID drops the elevation at once
        await self.web._owner_console("id remove boss")
        me = await self.api(boss, "GET", "/api/me")
        self.assertEqual(("op", False), (me["role"], me["ownerId"]))
        await self.web._owner_console("id add Steve")
        self.assertIn("steve", self.web.store.owner_keys())
        actions = [e["action"] for e in self.web.store.audit_entries(limit=50)]
        for action in ("owner.elevate", "owner.token", "owner.id.remove", "owner.id.add"):
            self.assertIn(action, actions)

    async def test_sessions_from_before_the_upgrade_lose_owner_rights_at_once(self) -> None:
        boss = await self.as_player("boss", elevate=False)
        with self.web.store._connection:   # what a 2.0 owner session looks like after the upgrade
            self.web.store._connection.execute(
                "UPDATE sessions SET role = 'owner', ops = '[]', elevated = 0, role_checked = ?", (time.time(),))
        me = await self.api(boss, "GET", "/api/me")
        self.assertEqual(("op", False), (me["role"], "site" in [w["id"] for w in me["widgets"]]))
        await self.api(boss, "GET", "/api/widget/site", expect=404)

    async def test_ops_manage_only_their_own_servers(self) -> None:
        opal = await self.as_player("opal")                  # OP of survival only
        me = await self.api(opal, "GET", "/api/me")
        self.assertEqual(("op", [{"id": "survival", "name": "生存服"}], []), (me["role"], me["opServers"], me["manage"]))
        ids = [w["id"] for w in me["widgets"]]
        self.assertIn("online", ids)
        for hidden in ("audit", "birthdays", "site", "jcoin_admin"):   # website-wide: owners by default
            self.assertNotIn(hidden, ids)
        online = await self.api(opal, "GET", "/api/widget/online")
        self.assertEqual(["survival"], [s["id"] for s in online["servers"]])
        await self.api(opal, "GET", "/api/inventory?player=Steve&server=survival")
        await self.api(opal, "GET", "/api/inventory?player=Steve&server=lobby", expect=403)
        await self.api(opal, "GET", "/api/audit?scope=all", expect=403)
        await self.api(opal, "PUT", "/api/ext/jcoin/settings", {"coin": "x", "taxPercent": 1}, expect=403)
        inventories = await self.api(opal, "GET", "/api/widget/inventories")
        self.assertEqual(["survival"], [s["id"] for s in inventories["servers"]])
        # management.audit: op → OPs of any server may read all entries
        await self.web.stop()
        self.web.options = replace(self.web.options, management={"audit": "op"})
        await self.web.start()
        self.social._register()
        await self.api(opal, "GET", "/api/audit?scope=all")

    async def test_sessions_widget_replaces_the_design_panel_logout(self) -> None:
        steve = await self.as_player("steve")
        settings = (await self.api(steve, "GET", "/api/me"))["settings"]
        self.assertIn("sessions", [w["id"] for t in settings["layout"]["tabs"] for w in t["widgets"]])
        widget = await self.api(steve, "GET", "/api/widget/sessions")
        self.assertEqual(("Steve", False, False), (widget["name"], widget["ownerId"], widget["elevated"]))
        # removed by the player and saved: it stays removed
        layout = settings["layout"]
        layout["tabs"][0]["widgets"] = [w for w in layout["tabs"][0]["widgets"] if w["id"] != "sessions"]
        await self.api(steve, "PUT", "/api/settings", {"layout": layout})
        settings = (await self.api(steve, "GET", "/api/me"))["settings"]
        self.assertNotIn("sessions", [w["id"] for t in settings["layout"]["tabs"] for w in t["widgets"]])

    # ------------------------------------------------------------ social: relations, profiles

    async def test_privacy_follows_friends_and_blocks(self) -> None:
        steve, alex = await self.as_player("steve"), await self.as_player("alex")
        S = "/api/ext/social/"
        await self.api(alex, "POST", S + "follow", {"name": "Steve"}, expect=403)        # default: nobody may follow
        profile = await self.api(alex, "GET", S + "profile/Steve")
        self.assertFalse(profile["canView"])
        self.assertNotIn("markdown", profile)
        await self.api(steve, "PUT", S + "privacy", {"follow": "everyone", "profile_view": "everyone", "dm": "friends"})
        await self.api(steve, "PUT", S + "profile", {"markdown": "# {{name}}\n{{jcoin}} {{papi %player_level%}}",
                                                     "gender": "male", "status": "在挖矿"})
        await self.api(alex, "POST", S + "follow", {"name": "steve"})
        view = await self.api(alex, "GET", S + "profile/Steve")
        self.assertTrue(view["canView"])
        self.assertEqual(("男", "在挖矿", "12"), (view["vars"]["gender"], view["vars"]["status"], view["vars"]["papi"]["%player_level%"]))
        self.assertFalse(view["canDm"])
        await self.api(alex, "GET", S + "profile/Steve/markdown", expect=403)          # reuse not allowed
        # friends after following back; the DM channel opens only between friends
        await self.api(alex, "PUT", S + "privacy", {"follow": "self", "dm": "friends"})
        await self.api(steve, "POST", S + "follow", {"name": "alex"}, expect=403)  # nobody may follow Alex
        # 1.2: levels that make no sense for following are not offered any more
        await self.api(alex, "PUT", S + "privacy", {"follow": "no_following"}, expect=400)
        await self.api(alex, "PUT", S + "privacy", {"follow": "following"})   # only those Alex follows (Steve)
        relations = await self.api(steve, "POST", S + "follow", {"name": "alex"})
        self.assertTrue(relations["friend"])
        dm = await self.api(alex, "POST", S + "dm/Steve")
        channel = dm["channel"]["id"]
        await self.api(alex, "POST", S + f"channel/{channel}/messages", {"html": "<b>hi</b><script>x</script>"})
        await asyncio.sleep(0.05)
        self.assertEqual("Steve", self.minecraft.told[-1][1]["to"])
        messages = await self.api(steve, "GET", S + f"channel/{channel}")
        self.assertEqual("<b>hi</b>", messages["messages"][-1]["html"])
        dms = await self.api(steve, "GET", S + "dms")
        self.assertEqual(1, dms["conversations"][0]["unread"])
        # an in-game whisper between friends lands in the same conversation
        await self.social.on_game_event("survival", "social_whisper", {"player": "Steve", "to": "Alex", "text": "游戏里说"})
        messages = await self.api(alex, "GET", S + f"channel/{channel}")
        self.assertEqual(("游戏里说", "survival"), (messages["messages"][-1]["html"], messages["messages"][-1]["server"]))
        # 拒绝被关注 and blocking end the friendship
        await self.api(steve, "DELETE", S + "follower/alex")
        await self.api(alex, "POST", S + f"channel/{channel}/messages", {"html": "还在吗"}, expect=403)
        await self.api(steve, "POST", S + "block", {"name": "alex"})
        await self.api(alex, "POST", S + "follow", {"name": "Steve"}, expect=403)
        blocks = await self.api(steve, "GET", "/api/widget/social_blocks")
        self.assertEqual(["Alex"], [b["name"] for b in blocks["blocks"]])
        await self.api(steve, "DELETE", S + "block/alex")
        await self.api(alex, "POST", S + "follow", {"name": "Steve"})

    async def test_attachments_are_compressed_within_the_quota(self) -> None:
        from PIL import Image
        steve = await self.as_player("steve")
        self.social.options = replace(self.social.options, quota_bytes=200_000)
        image = Image.new("RGB", (300, 300), (200, 30, 30))
        raw = io.BytesIO()
        image.save(raw, "PNG", compress_level=0)
        S = "/api/ext/social/"
        async with steve.post(self.base + S + "attachments", data=raw.getvalue(), headers={
                "X-Requested-With": "mcweb", "Content-Type": "image/png", "X-File-Name": "red.png"}) as response:
            self.assertEqual(200, response.status, await response.text())
            result = await response.json()
        item = result["attachments"][0]
        self.assertEqual(("red.png", "image"), (item["filename"], item["kind"]))
        self.assertLess(item["storedSize"], item["originalSize"] // 10)
        async with steve.get(self.base + item["url"]) as response:
            body = await response.read()
            self.assertEqual("image/png", response.headers["Content-Type"])
        self.assertEqual((300, 300), Image.open(io.BytesIO(body)).size)
        noise = random.Random(1).randbytes(250_000)
        async with steve.post(self.base + S + "attachments", data=noise, headers={
                "X-Requested-With": "mcweb", "Content-Type": "application/octet-stream", "X-File-Name": "x.bin"}) as response:
            self.assertEqual(413, response.status)
        alex = await self.as_player("alex")
        await self.api(alex, "GET", item["url"], expect=403)          # Steve's profile is private

    # ------------------------------------------------------------ social: channels

    async def test_public_channel_moderation_game_chat_and_export(self) -> None:
        S = "/api/ext/social/"
        steve, alex = await self.as_player("steve"), await self.as_player("alex")
        boss = await self.as_player("boss")                   # elevated owner
        state = (await self.api(steve, "GET", "/api/widget/social_channel"))["channel"]
        self.assertFalse(state["canRead"])
        await self.api(steve, "GET", S + "channel/1", expect=403)
        await self.api(steve, "POST", S + "channel/1/join")
        await self.api(alex, "POST", S + "channel/1/join")
        sent = await self.api(steve, "POST", S + "channel/1/messages", {"html": '<font color="#ff0000">红</font>字'})
        await asyncio.sleep(0.05)
        self.assertEqual({"survival", "lobby"}, {sid for sid, _ in self.minecraft.said})
        # the moderators choose the servers
        await self.api(steve, "PUT", S + "bridge", {"servers": {}}, expect=403)
        await self.api(boss, "PUT", S + "moderator", {"name": "steve", "moderator": True})
        await self.api(steve, "POST", S + "channel/1/mute", {"name": "boss", "seconds": 60}, expect=403)   # owners: 100
        bridge = await self.api(steve, "PUT", S + "bridge", {"servers": {"lobby": {"toGame": False, "fromGame": False}}})
        self.assertEqual({"lobby": False, "survival": True}, {s["id"]: s["toGame"] for s in bridge["servers"]})
        await self.social.on_game_event("lobby", "social_chat", {"player": "Notch", "text": "hi", "line": "<Notch> hi"})
        await self.social.on_game_event("survival", "social_chat", {"player": "Notch", "text": "yo", "line": "<Notch> yo",
                                                                    "html": "<b>&lt;Notch&gt;</b> yo"})
        messages = (await self.api(alex, "GET", S + "channel/1"))["messages"]
        game = [m for m in messages if m["kind"] == "game"]
        self.assertEqual([("survival", "生存服", "<b>&lt;Notch&gt;</b> yo")], [(m["server"], m["serverName"], m["html"]) for m in game])
        self.assertEqual('<span data-mx-color="#FF0000">红</span>字', messages[0]["html"])
        # edit with history; a moderator hides Alex's message (visible to Alex and moderators only)
        await self.api(steve, "PUT", S + f"message/{sent['id']}", {"html": "改过了"})
        history = await self.api(steve, "GET", S + f"message/{sent['id']}/history")
        self.assertEqual(["edit"], [h["action"] for h in history["history"]])
        mine = await self.api(alex, "POST", S + "channel/1/messages", {"html": "广告"})
        await self.api(alex, "POST", S + f"message/{sent['id']}/hide", {}, expect=403)
        await self.api(steve, "POST", S + f"message/{mine['id']}/hide", {"hidden": True})
        late = await self.api(boss, "GET", S + "channel/1")      # owner reads without joining
        self.assertTrue(next(m for m in late["messages"] if m["id"] == mine["id"])["hidden"])
        carol = await self.as_player("carol")
        await self.api(carol, "POST", S + "channel/1/join")
        self.assertNotIn(mine["id"], [m["id"] for m in (await self.api(carol, "GET", S + "channel/1"))["messages"]])
        self.assertIn(mine["id"], [m["id"] for m in (await self.api(alex, "GET", S + "channel/1"))["messages"]])
        # mute (0 = forever), then ban: Alex sees nothing sent after the ban but can still export
        await self.api(steve, "POST", S + "channel/1/mute", {"name": "alex", "seconds": 0})
        await self.api(alex, "POST", S + "channel/1/messages", {"html": "x"}, expect=403)
        await self.api(alex, "POST", S + "channel/1/mute", {"name": "steve", "seconds": 60}, expect=403)
        await self.api(steve, "POST", S + "channel/1/ban", {"name": "alex", "banned": True})
        await asyncio.sleep(0.01)
        after = await self.api(steve, "POST", S + "channel/1/messages", {"html": "封禁之后"})
        visible = [m["id"] for m in (await self.api(alex, "GET", S + "channel/1"))["messages"]]
        self.assertNotIn(after["id"], visible)
        exported = await self.api(alex, "GET", S + "export/1?format=txt")
        self.assertIn("改过了（已编辑）", exported["content"])
        self.assertNotIn("封禁之后", exported["content"])
        html = await self.api(alex, "GET", S + "export/1?format=html")
        self.assertIn("<!doctype html>", html["content"])
        audit = [e["action"] for e in self.web.store.audit_entries(limit=50)]
        for action in ("social.moderator", "social.bridge", "social.hide", "social.mute", "social.ban"):
            self.assertIn(action, audit)

    async def test_red_packets(self) -> None:
        S = "/api/ext/social/"
        steve, alex = await self.as_player("steve"), await self.as_player("alex")
        for who in (steve, alex):
            await self.api(who, "POST", S + "channel/1/join")
        self.jcoin.store.admin_change("Steve", "test", value=100)
        await self.api(steve, "POST", S + "channel/1/redpacket", {"count": 3, "total": 500}, expect=409)   # 余额不足
        sent = await self.api(steve, "POST", S + "channel/1/redpacket", {"count": 3, "total": 90, "mode": "even"})
        self.assertEqual(10, self.jcoin.store.balance("Steve"))
        claimed = await self.api(alex, "POST", S + f"redpacket/{sent['packet']}/claim")
        self.assertEqual(30, claimed["amount"])
        await self.api(alex, "POST", S + f"redpacket/{sent['packet']}/claim", expect=409)
        self.assertEqual(30, self.jcoin.store.balance("Alex"))
        # after refund_hours the rest goes back
        with self.social.store.db:
            self.social.store.db.execute("UPDATE red_packets SET created = ?", (time.time() - 25 * 3600,))
        await self.social.web.refund_packets()
        self.assertEqual(70, self.jcoin.store.balance("Steve"))
        detail = (await self.api(steve, "GET", S + f"redpacket/{sent['packet']}"))["packet"]
        self.assertEqual((True, 60, 1), (detail["refunded"], detail["left"], detail["claimed"]))

    # ------------------------------------------------------------ social: teams

    async def test_teams(self) -> None:
        S = "/api/ext/social/"
        steve, alex, carol = await self.as_player("steve"), await self.as_player("alex"), await self.as_player("carol")
        boss = await self.as_player("boss")
        await self.api(steve, "POST", S + "teams", {"name": "矿工联盟"}, expect=409)       # 5000 needed
        self.jcoin.store.admin_change("Steve", "test", value=6000)
        self.jcoin.store.set_setting("tax_percent", 10)
        home = await self.api(steve, "POST", S + "teams", {"name": "矿工联盟"})
        team = home["team"]
        self.assertEqual(("leader", 1, 15, 2), (team["myRole"], team["level"], team["cap"], team["viceCap"]))
        self.assertEqual(1000, self.jcoin.store.balance("Steve"))
        await self.api(steve, "PUT", S + "team/settings", {"joinMode": "condition", "joinCondition": "jcoin >= 50"})
        await self.api(alex, "POST", S + f"team/{team['id']}/join", expect=403)
        self.jcoin.store.admin_change("Alex", "test", value=100)
        await self.api(alex, "POST", S + f"team/{team['id']}/join")
        await self.api(steve, "PUT", S + "team/settings", {"joinMode": "condition", "joinCondition": "papi %player_level% >= 20"})
        await self.api(carol, "POST", S + f"team/{team['id']}/join", expect=403)          # level 12
        await self.api(steve, "PUT", S + "team/settings", {"joinMode": "open"})
        await self.api(carol, "POST", S + f"team/{team['id']}/join")
        # contributions pay the transfer tax; the board and jcoin's task condition see them
        result = await self.api(alex, "POST", S + "team/contribute", {"amount": 100})
        self.assertEqual((10, 90), (result["tax"], result["received"]))
        self.assertEqual(100, self.social.contributed("Alex", 0))
        await self.api(alex, "POST", S + "team/upgrade", expect=403)
        await self.api(steve, "POST", S + "team/contribute", {"amount": 1000})
        await self.api(steve, "POST", S + "team/upgrade", expect=409)        # pool 990 < 5000 × level 1
        with self.social.store.db:
            self.social.store.db.execute("UPDATE teams SET pool = pool + 5000")
        admin = await self.api(steve, "POST", S + "team/upgrade")
        self.assertEqual((2, 20, 990), (admin["team"]["level"], admin["team"]["cap"], admin["team"]["pool"]))
        board = await self.api(alex, "GET", "/api/widget/social_team_board")
        self.assertEqual(["Steve", "Alex"], [r["name"] for r in board["all"]])
        # subsidy: from the pool with tax
        before = self.jcoin.store.balance("Carol")
        await self.api(steve, "POST", S + "team/subsidy", {"name": "carol", "amount": 50})
        self.assertEqual(before + 45, self.jcoin.store.balance("Carol"))
        # roles, transfer, leaving keeps contributions
        await self.api(steve, "POST", S + "team/role", {"name": "alex", "role": "vice"})
        await self.api(alex, "POST", S + "team/remove", {"name": "steve"}, expect=403)
        await self.api(steve, "POST", S + "team/leave", expect=409)
        await self.api(alex, "POST", S + "team/leave", expect=409)                   # 2.5.0: not within 2 hours of joining
        with self.social.store.db:
            self.social.store.db.execute("UPDATE team_members SET joined = joined - 7200 WHERE name_key = 'alex'")
        await self.api(alex, "POST", S + "team/leave")
        self.assertEqual(0, self.social.contributed("Alex", 0))                       # no team now
        self.assertEqual(100, self.social.store.contributed("Alex", 0, team["id"]))    # the record is kept
        # the pool log: only owners delete
        log = (await self.api(steve, "GET", "/api/widget/social_team_admin"))["log"]
        self.assertIn("subsidy", [r["kind"] for r in log])
        await self.api(steve, "DELETE", S + "team/log", {}, expect=403)
        removed = await self.api(boss, "DELETE", S + f"team/{team['id']}/log", {"ids": [log[0]["id"]]})
        self.assertEqual(1, removed["removed"])
        # team channel: members only; owners read every team channel
        channel = team["channel"]
        await self.api(carol, "POST", S + f"channel/{channel}/messages", {"html": "队内消息"})
        await self.api(alex, "GET", S + f"channel/{channel}", expect=403)
        await self.api(boss, "GET", S + f"channel/{channel}")
        # an inactive leader is replaced by the member who contributed most
        with self.social.store.db:
            self.social.store.db.execute("UPDATE activity SET web = 0, game = 0 WHERE name_key = 'steve'")
            self.social.store.db.execute("UPDATE team_members SET joined = 0 WHERE name_key = 'steve'")
        for row in self.web.store.sessions_of("steve"):
            self.web.store.delete_session_hash("steve", row["token_hash"])
        await self.social.web.check_inactive_leaders()
        members = {m["name_key"]: m["role"] for m in self.social.store.team_members(team["id"])}
        self.assertEqual({"carol": "leader"}, members)
