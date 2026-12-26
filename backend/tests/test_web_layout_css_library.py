"""1.4.0: page layout (tabs + grid), public CSS library, server skin library,
plugin check, sessions, dynmap proxy access, version comparison."""
import base64
import io
import unittest
from dataclasses import replace

import tests.support  # noqa: F401,I001 - puts the module sources on sys.path
from module_plugins.catalog import classify, dynmap_addons
from module_plugins.latest import compare, same_version
from module_mcwebsite.widgets.catalog import (
    BY_ID,
    merge_saved,
    normalise_settings,
    sizes,
)
from module_mcwebsite.widgets.layout import default_layout, normalise_layout, overlaps

from tests.test_web_basics import FakeMinecraft, FakeRequestError, WebsiteTest


def png(colour=(10, 200, 10, 255)) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGBA", (64, 64), colour).save(buffer, "PNG")
    return buffer.getvalue()


class LayoutTest(unittest.TestCase):
    SIZES = {"server": (3, 2, 4, 3), "account": (3, 3, 4, 5), "skin": (3, 4, 4, 5)}

    def test_default_is_home_with_server_overview(self) -> None:
        layout = normalise_layout(None, self.SIZES)
        self.assertEqual(default_layout(), layout)
        self.assertEqual(["server", "sessions"], [w["id"] for w in layout["tabs"][0]["widgets"]])

    def test_sizes_are_clamped_and_overlaps_pushed_down(self) -> None:
        layout = normalise_layout({"tabs": [{"id": "a", "name": "A", "widgets": [
            {"id": "server", "x": 8, "y": 0, "w": 1, "h": 1},      # below the minimum, past the edge
            {"id": "account", "x": 0, "y": 0, "w": 30, "h": 4},    # wider than the grid
            {"id": "nope", "x": 0, "y": 0, "w": 3, "h": 3},        # unknown widget
        ]}]}, self.SIZES)
        items = layout["tabs"][0]["widgets"]
        server = next(i for i in items if i["id"] == "server")
        account = next(i for i in items if i["id"] == "account")
        self.assertEqual((3, 2, 7), (server["w"], server["h"], server["x"]))
        self.assertEqual(10, account["w"])
        self.assertFalse(overlaps(server, account))
        self.assertEqual(2, len(items))

    def test_a_widget_belongs_to_one_tab_and_tab_ids_are_unique(self) -> None:
        layout = normalise_layout({"tabs": [
            {"id": "a", "name": "  A  ", "widgets": [{"id": "skin", "x": 0, "y": 0, "w": 4, "h": 5}]},
            {"id": "b", "name": "B", "widgets": [{"id": "skin", "x": 0, "y": 0, "w": 4, "h": 5}]},
            {"id": "a", "name": "dup", "widgets": []},
            {"id": "share", "name": "reserved", "widgets": []},
            {"id": "bad id!", "name": "x", "widgets": []},
        ], "gap": False, "share": {"hidden": True}}, self.SIZES)
        self.assertEqual(["a", "b"], [t["id"] for t in layout["tabs"]])
        self.assertEqual("A", layout["tabs"][0]["name"])
        self.assertEqual([], layout["tabs"][1]["widgets"])
        self.assertFalse(layout["gap"])
        self.assertTrue(layout["share"]["hidden"])

    def test_widgets_of_a_higher_role_keep_their_place(self) -> None:
        visible_owner = list(BY_ID.values())
        stored = merge_saved({}, {"layout": {"tabs": [{"id": "ops", "name": "运维", "widgets": [
            {"id": "site", "x": 0, "y": 0, "w": 4, "h": 4}, {"id": "server", "x": 4, "y": 0, "w": 4, "h": 3}]}]}},
            visible_owner)
        player = [w for w in visible_owner if w.tier in {"guest", "player"}]
        # As a player (lost OP for a while): site is not shown and not lost.
        shown = normalise_settings(stored, player)
        self.assertEqual(["server"], [w["id"] for w in shown["layout"]["tabs"][0]["widgets"]])
        saved_as_player = merge_saved(stored, {"layout": shown["layout"]}, player)
        back = normalise_settings(saved_as_player, visible_owner)
        self.assertEqual({"server", "site"}, {w["id"] for w in back["layout"]["tabs"][0]["widgets"]})

    def test_viewer_pose_and_rotation(self) -> None:
        settings = normalise_settings({"viewer": {"pose": "sit", "rotateDirection": -1, "rotateSpeed": 999,
                                                  "animationSpeed": 1}}, list(BY_ID.values()))
        self.assertEqual(("sit", -1, 300, 10), tuple(settings["viewer"][k] for k in
                                                       ("pose", "rotateDirection", "rotateSpeed", "animationSpeed")))
        self.assertEqual("idle", normalise_settings({"viewer": {"pose": "dance"}}, [])["viewer"]["pose"])
        self.assertIn("css", sizes(list(BY_ID.values())))


class CatalogTest(unittest.TestCase):
    def test_classification(self) -> None:
        self.assertEqual("required", classify({"name": "AuthMe"}, set())[0])
        self.assertEqual("optional", classify({"name": "Slimefun"}, set())[0])
        self.assertEqual("optional", classify({"name": "CMI"}, {"CMI"})[0])
        self.assertEqual("optional", classify({"name": "Dynmap-Towny", "depend": ["dynmap"]}, set())[0])
        self.assertEqual("unrelated", classify({"name": "WorldEdit"}, set())[0])
        addons = dynmap_addons([{"name": "dynmap"}, {"name": "MatrixChatBridge", "softDepend": ["dynmap"]},
                                {"name": "Dynmap-Residence", "depend": ["dynmap"], "version": "1", "enabled": True}])
        self.assertEqual(["Dynmap-Residence"], [a["name"] for a in addons])

    def test_version_comparison(self) -> None:
        self.assertTrue(same_version("v2.11.6", "2.11.6"))
        self.assertEqual("latest", compare("15.12.6", "15.12.6"))
        self.assertEqual("outdated", compare("5.3.0", "5.3.5"))
        self.assertEqual("newer", compare("1.4.0-beta.1", "1.3.1-alpha.1"))
        self.assertEqual("different", compare("3.7-SNAPSHOT-968", "3.7-beta-8"))


class LibraryMinecraft(FakeMinecraft):
    def __init__(self) -> None:
        super().__init__()
        self.custom = {"knight": {"url": "https://textures.minecraft.net/texture/" + "11" * 32, "variant": "classic"}}

    def servers(self):
        servers = super().servers()
        servers[0]["address"] = "127.0.0.1"
        return servers

    async def request(self, server_id, action, data, timeout=10):
        if action == "web.skin.library.list":
            self.requests.append((action, data))
            return {"skins": [{"name": n, **v} for n, v in sorted(self.custom.items())]}
        if action == "web.skin.library.add":
            self.requests.append((action, data))
            if data["name"] in self.custom:
                raise FakeRequestError("服务器上已经有名为 " + data["name"] + " 的皮肤")
            url = "https://textures.minecraft.net/texture/" + base64.b64decode(data["png"])[-40:].hex()[:64]
            self.custom[data["name"]] = {"url": url, "variant": data["variant"]}
            return {"name": data["name"], "url": url, "variant": data["variant"]}
        if action == "web.skin.library.remove":
            self.requests.append((action, data))
            del self.custom[data["name"]]
            return {"name": data["name"], "removed": True}
        if action == "web.plugins":
            return {"server": "Paper 1.21.1", "minecraftVersion": "1.21.1", "plugins": [
                {"name": "AuthMe", "version": "5.6.0", "enabled": True},
                {"name": "PlaceholderAPI", "version": "2.11.6", "enabled": False},
                {"name": "WorldEdit", "version": "7.3", "enabled": True}],
                "dynmap": {"enabled": True, "webServer": True, "port": 8123, "bind": "0.0.0.0"}}
        return await super().request(server_id, action, data, timeout)


class Website140Test(WebsiteTest):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = LibraryMinecraft
        LibraryMinecraft.__init__(self.minecraft)
        self.web.app.options = replace(self.web.app.options, plugins_check_latest=False, dynmap_url="")
        downloads = {}

        async def download(url):  # textures.minecraft.net: a different colour per texture
            return downloads.setdefault(url, png((len(downloads) * 40 % 255, 20, 30, 255)))
        self.web.app._download_png = download

    async def test_public_css_library(self) -> None:
        await self.login("steve", "pw-steve")
        self.assertEqual(200, (await self.call("PUT", "/api/css/slots/1", {"css": ":root{--accent:#123456}"}))[0])
        status, published, _ = await self.call("POST", "/api/css/slots/1/publish", {"name": "海蓝", "category": "dark"})
        self.assertEqual(200, status, published)
        status, _, _ = await self.call("POST", "/api/css/slots/1/publish", {"name": "海蓝", "category": "light"})
        self.assertEqual(409, status)  # names are unique
        self.assertEqual(400, (await self.call("POST", "/api/css/slots/1/publish", {"name": "x", "category": "dark"}))[0])
        self.assertEqual(400, (await self.call("POST", "/api/css/slots/2/publish", {"name": "空的", "category": "dark"}))[0])

        alex = self.client()
        await self.login("opal", "pw-opal", session=alex)
        _, library, _ = await self.call("GET", "/api/css/library?category=dark", session=alex)
        self.assertEqual(["深色", "下界", "末地", "海蓝"], [e["name"] for e in library["entries"]])
        self.assertTrue(library["entries"][3]["canEdit"])  # OP
        # the library is not used directly: loaded into a slot, then that slot is enabled
        status, state, _ = await self.call("POST", "/api/css/slots/2/load", {"from": f"public:{published['id']}"}, session=alex)
        self.assertEqual(200, status, state)
        self.assertEqual("公共库 · 海蓝", state["slots"][1]["sourceName"])
        await self.call("POST", "/api/css/slots/2/enable", session=alex)
        _, body, _ = await self.call("GET", "/api/css", session=alex)
        self.assertEqual(":root{--accent:#123456}", body)
        _, state, _ = await self.call("POST", "/api/css/slots/3/enable", session=alex)   # an empty slot: default look
        self.assertEqual(3, state["active"])
        self.assertEqual("", (await self.call("GET", "/api/css", session=alex))[1])
        await alex.close()

    async def test_plugin_widget_and_map(self) -> None:
        await self.login("opal", "pw-opal")
        _, data, _ = await self.call("GET", "/api/widget/plugins")
        server = data["servers"][0]
        self.assertEqual(["AuthMe", "PlaceholderAPI", "WorldEdit"], [p["name"] for p in server["plugins"]])
        self.assertEqual(["required", "required", "unrelated"], [p["category"] for p in server["plugins"]])
        self.assertEqual(["PlaceholderAPI"], server["missingRequired"])  # installed but not enabled

        self.minecraft.integrations["dynmap"] = "3.7"
        _, me, _ = await self.call("GET", "/api/me")
        self.assertIn("map", [w["id"] for w in me["widgets"]])
        _, mapped, _ = await self.call("GET", "/api/widget/map")
        embed = mapped["servers"][0]["embed"]
        self.assertTrue(embed.startswith("/map/") and embed.endswith("/survival/"))
        self.assertEqual("http://127.0.0.1:8123", self.web.app.dynmap_targets()["survival"])
        # 2.11.0-beta.5: the dynmap address is shown to the server's OPs only
        self.assertEqual("http://127.0.0.1:8123", mapped["servers"][0]["address"])
        player = self.client()
        await self.login("steve", "pw-steve", session=player)
        _, seen, _ = await self.call("GET", "/api/widget/map", session=player)
        self.assertEqual(("survival", ""), (seen["servers"][0]["id"], seen["servers"][0]["address"]))
        await player.close()
        anonymous = self.client()
        async with anonymous.get(self.base + "/map/" + "0" * 32 + "/survival/") as response:
            self.assertEqual(403, response.status)
        await anonymous.close()

    async def test_players_do_not_see_the_plugin_check(self) -> None:
        await self.login("steve", "pw-steve")
        self.assertEqual(404, (await self.call("GET", "/api/widget/plugins"))[0])
        self.assertEqual(403, (await self.call("POST", "/api/plugins/check"))[0])
        _, feedback, _ = await self.call("GET", "/api/widget/feedback")
        self.assertNotIn("issues", feedback)
        self.assertTrue(feedback["links"]["newIssue"].endswith("template=feedback.yml"))

    async def test_sessions_list_and_revoke(self) -> None:
        await self.login("steve", "pw-steve")
        other = self.client()
        await self.login("steve", "pw-steve", session=other)
        _, data, _ = await self.call("GET", "/api/sessions")
        self.assertEqual([True, False], sorted((s["current"] for s in data["sessions"]), reverse=True))
        current = next(s for s in data["sessions"] if s["current"])
        self.assertEqual(400, (await self.call("DELETE", f"/api/sessions/{current['id']}"))[0])
        _, revoked, _ = await self.call("DELETE", "/api/sessions/others")
        self.assertEqual(1, revoked["count"])
        self.assertEqual(401, (await self.call("GET", "/api/sessions", session=other))[0])
        await other.close()


# Only the tests above; the inherited website tests already run in test_web_basics.
for _name in dir(WebsiteTest):
    if _name.startswith("test_") and _name not in Website140Test.__dict__:
        setattr(Website140Test, _name, None)
