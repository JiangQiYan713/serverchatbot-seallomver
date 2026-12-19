"""1.4.1: animated item textures (APNG), banners with patterns and their
recipe data, heads drawn as cubes, glint defaults, icon sets that stay
usable while a changed set is prepared."""
import io
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.inventory.icons.layers import AssetLayers, extract_assets, frame_at
from module_mcwebsite.inventory.icons.render import IconRenderer, render_head
from module_mcwebsite.inventory.routes import InventoryRoutes

from tests.test_web_item_icon_overlays import png, zip_bytes


def strip(colours, size=16) -> bytes:
    """An animation strip: one square frame per colour."""
    from PIL import Image

    image = Image.new("RGBA", (size, size * len(colours)))
    for index, colour in enumerate(colours):
        image.paste(Image.new("RGBA", (size, size), colour), (0, index * size))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def open_png(data: bytes):
    from PIL import Image

    return Image.open(io.BytesIO(data))


class AssetTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name) / "v"
        banner_base = png((200, 200, 200, 255), (64, 64))
        with zip_bytes({
            "assets/minecraft/models/item/generated.json": {},
            "assets/minecraft/models/item/fan.json": {"parent": "item/generated", "textures": {"layer0": "item/fan"}},
            "assets/minecraft/textures/item/fan.png": strip([(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)]),
            "assets/minecraft/textures/item/fan.png.mcmeta": {"animation": {"frametime": 2}},
            "assets/minecraft/models/item/odd.json": {"parent": "item/generated", "textures": {"layer0": "item/odd"}},
            "assets/minecraft/textures/item/odd.png": strip([(255, 0, 0, 255), (0, 255, 0, 255)]),
            "assets/minecraft/textures/item/odd.png.mcmeta": {"animation": {"frames": [
                {"index": 1, "time": 10}, 0, {"index": 9}, "x"]}},
            "assets/minecraft/models/item/white_banner.json": {"parent": "item/template_banner"},
            "assets/minecraft/models/item/template_banner.json": {"parent": "builtin/entity",
                                                                  "textures": {"particle": "block/oak_planks"}},
            "assets/minecraft/textures/block/oak_planks.png": png((160, 120, 60, 255)),
            "assets/minecraft/textures/entity/banner_base.png": banner_base,
            "assets/minecraft/textures/entity/banner/base.png": png((255, 255, 255, 255), (64, 64)),
            "assets/minecraft/textures/entity/banner/stripe_bottom.png": png((255, 255, 255, 255), (64, 64)),
            "assets/minecraft/textures/entity/player/wide/steve.png": png((10, 120, 200, 255), (64, 64)),
        }) as archive:
            extract_assets(archive, root, only_minecraft=True)
        self.renderer = IconRenderer(AssetLayers([root]))

    def tearDown(self) -> None:
        self.renderer.layers.close()
        self.directory.cleanup()

    def test_animated_texture_gives_an_animated_png(self) -> None:
        image = open_png(self.renderer.render("minecraft:fan"))
        self.assertTrue(getattr(image, "is_animated", False))
        self.assertEqual(3, image.n_frames)
        colours = []
        for index in range(3):
            image.seek(index)
            colours.append(image.convert("RGBA").getpixel((32, 32))[:3])
            self.assertEqual(100, image.info["duration"])  # 2 ticks
        self.assertEqual([(255, 0, 0), (0, 255, 0), (0, 0, 255)], colours)

    def test_frames_with_custom_times_and_bad_entries(self) -> None:
        image = open_png(self.renderer.render("minecraft:odd"))
        self.assertEqual(2, image.n_frames)
        self.assertEqual(500, image.info["duration"])     # index 1 for 10 ticks first
        self.assertEqual(1, frame_at([(1, 10), (0, 1)], 0))
        self.assertEqual(0, frame_at([(1, 10), (0, 1)], 10))
        self.assertEqual(1, frame_at([(1, 10), (0, 1)], 11))

    def test_banner_is_drawn_with_its_layers_not_planks(self) -> None:
        plain = open_png(self.renderer.render("minecraft:white_banner")).convert("RGBA")
        self.assertNotEqual((160, 120, 60), plain.getpixel((32, 30))[:3])
        red = open_png(self.renderer.render("minecraft:white_banner", banner=[("minecraft:stripe_bottom", "red")]))
        self.assertEqual((0xB0, 0x2E, 0x26), red.convert("RGBA").getpixel((32, 30))[:3])
        self.assertIsNone(self.renderer.image("minecraft:no_such_banner"))

    def test_heads_are_cubes(self) -> None:
        from PIL import Image

        skin = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        skin.paste(Image.new("RGBA", (32, 16), (200, 50, 50, 255)), (0, 0))
        buffer = io.BytesIO()
        skin.save(buffer, "PNG")
        icon = open_png(render_head(buffer.getvalue())).convert("RGBA")
        box = icon.getchannel("A").getbbox()
        self.assertGreater(box[3] - box[1], 40)                # a cube, not a flat slab
        self.assertGreater(box[2] - box[0], 40)
        self.assertIsNotNone(self.renderer.render("minecraft:player_head"))

    def test_old_skins_with_an_opaque_hat_hide_it(self) -> None:
        from PIL import Image

        skin = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
        skin.paste(Image.new("RGBA", (32, 16), (200, 50, 50, 255)), (0, 0))   # head
        skin.paste(Image.new("RGBA", (32, 16), (0, 0, 0, 255)), (32, 0))      # solid black hat
        buffer = io.BytesIO()
        skin.save(buffer, "PNG")
        icon = open_png(render_head(buffer.getvalue())).convert("RGBA")
        centre = icon.getpixel((32, 32))
        self.assertGreater(centre[0], 60)                      # the red head shows, not the black hat


class DecorateTest(unittest.TestCase):
    def test_glint_defaults(self) -> None:
        glint = InventoryRoutes._glint_default
        self.assertEqual({"glint": True}, glint({"id": "minecraft:enchanted_book"}, []))
        self.assertEqual({}, glint({"id": "minecraft:enchanted_book", "glint": False}, []))
        self.assertEqual({"glint": True}, glint({"id": "minecraft:potion", "potion": "minecraft:swiftness"}, ["速度"]))
        self.assertEqual({}, glint({"id": "minecraft:potion", "potion": "minecraft:water"}, []))
        self.assertEqual({}, glint({"id": "minecraft:stone"}, []))

    def test_banner_recipe_data(self) -> None:
        names = {"block.minecraft.banner.creeper.black": "黑色苦力怕盾徽"}
        data = InventoryRoutes._banner({"id": "minecraft:white_banner", "patterns": [
            {"pattern": "minecraft:creeper", "color": "black"},
            {"pattern": "minecraft:stripe_bottom", "color": "red"},
            {"pattern": "bad pattern", "color": "red"}, {"pattern": "minecraft:x", "color": "nope"}, "x"]},
            names.get, None)
        self.assertEqual("white", data["base"])
        self.assertEqual(["黑色苦力怕盾徽", "stripe_bottom（red）"], [layer["label"] for layer in data["layers"]])
        self.assertEqual("minecraft:creeper_banner_pattern", data["layers"][0]["needs"])
        self.assertIsNone(data["layers"][1]["needs"])
        self.assertIn("minecraft:white_wool", data["names"])
        self.assertIn("minecraft:black_dye", data["names"])
        self.assertIsNone(InventoryRoutes._banner({"id": "minecraft:stone"}, names.get, None))
        self.assertIsNone(InventoryRoutes._banner({"id": "minecraft:sky_banner"}, names.get, None))


class IconSetTest(unittest.IsolatedAsyncioTestCase):
    async def test_previous_set_is_used_while_a_changed_one_prepares(self) -> None:
        class Ready:
            def __init__(self, ready: bool):
                self._ready, self.game_version, self.key, self.pack_keys = ready, "1.21.1", "", ()

            def ready(self) -> bool:
                return self._ready

            async def prepare(self, version, packs) -> None:
                return None

            root = Path(tempfile.gettempdir())

        routes = InventoryRoutes.__new__(InventoryRoutes)
        routes.options = type("O", (), {"server_packs": False, "resource_pack_url": "", "extra_pack_urls": ()})()
        routes.asset_sets, routes._ready_sets, routes._tasks, routes._pack_lists = {}, {}, set(), {}
        made = []
        routes.assets_factory = lambda: made.append(Ready(not made)) or made[-1]
        server = {"serverId": "s1"}
        first = await routes._assets_for(server, {"minecraftVersion": "1.21.1", "resourcePack": {"url": "https://a/x.zip", "sha1": "a" * 40}})
        self.assertTrue(first.ready())
        second = await routes._assets_for(server, {"minecraftVersion": "1.21.1", "resourcePack": {"url": "https://a/y.zip", "sha1": "b" * 40}})
        self.assertIs(first, second)          # the new set is not ready yet: keep the old one
        self.assertEqual(2, len(made))
        made[1]._ready = True
        third = await routes._assets_for(server, {"minecraftVersion": "1.21.1", "resourcePack": {"url": "https://a/y.zip", "sha1": "b" * 40}})
        self.assertIs(made[1], third)
        for task in list(routes._tasks):
            task.cancel()


if __name__ == "__main__":
    unittest.main()

