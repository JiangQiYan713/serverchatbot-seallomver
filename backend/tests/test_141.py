"""1.4.0: resource packs that change only some items (overlays by pack format,
textures / models outside item/ and block/), multi-element models drawn with
their display.gui transform, item-definition tints, extra pack URLs."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from module_mcwebsite.config.options import WebsiteOptions
from module_mcwebsite.inventory.icons.download import (
    client_pack_format,
    pack_format_of,
    url_pack,
)
from module_mcwebsite.inventory.icons.layers import (
    AssetLayers,
    extract_assets,
    overlay_entries,
    overlays_for,
    pack_roots,
)
from module_mcwebsite.inventory.icons.render import IconRenderer
from module_mcwebsite.inventory.icons.resolve import pick_model, tint_color

import tests.support  # noqa: F401 - puts the module sources on sys.path
from app.config.settings import load_yaml

EXAMPLE = Path(__file__).resolve().parents[1] / "modules_src" / "MCwebsite" / "config_MCwebsite.example.yml"


def png(colour, size=(16, 16)) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGBA", size, colour).save(buffer, "PNG")
    return buffer.getvalue()


def zip_bytes(files: dict[str, bytes | str | dict]) -> zipfile.ZipFile:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            if isinstance(data, dict):
                data = json.dumps(data)
            archive.writestr(name, data)
    buffer.seek(0)
    return zipfile.ZipFile(buffer)


CUBE = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": {
    side: {"texture": "#all"} for side in ("north", "south", "east", "west", "up", "down")}}],
    "display": {"gui": {"rotation": [30, 225, 0], "scale": [0.625, 0.625, 0.625]}}}


def furniture_pack() -> zipfile.ZipFile:
    """Like the Nyaawork furniture pack: CustomModelData overrides on a
    vanilla item, models / textures in their own folders, and an overlay
    with the 1.21.4+ item definition."""
    return zip_bytes({
        "pack.mcmeta": {"pack": {"pack_format": 34}, "overlays": {"entries": [
            {"directory": "overlay_itemmodel", "formats": [46, 64], "min_format": 46, "max_format": 69},
            {"directory": "../evil", "formats": [1, 99]},
        ]}},
        "assets/minecraft/models/item/firework_star.json": {
            "parent": "item/generated", "textures": {"layer0": "item/firework_star"},
            "overrides": [{"predicate": {"custom_model_data": 5001}, "model": "item/nw/chair"}]},
        "assets/minecraft/models/item/nw/chair.json": {**CUBE, "textures": {"all": "nw/wood"}},
        "assets/minecraft/textures/nw/wood.png": png((150, 100, 50, 255)),
        "assets/minecraft/shaders/core/x.fsh": "void main() {}",
        "overlay_itemmodel/assets/minecraft/items/firework_star.json": {"model": {
            "type": "range_dispatch", "property": "custom_model_data",
            "fallback": {"type": "model", "model": "item/firework_star"},
            "entries": [{"threshold": 5001, "model": {"type": "model", "model": "item/nw/chair",
                                                      "tints": [{"type": "constant", "value": -16776961}]}}]}},
        "overlay_itemmodel/assets/minecraft/shaders/y.fsh": "void main() {}",
        "../evil/assets/minecraft/items/x.json": "{}",
    })


def vanilla(target: Path) -> None:
    with zip_bytes({
        "version.json": {"id": "1.21.4", "pack_version": {"resource": 46, "data": 61}},
        "assets/minecraft/models/item/generated.json": {},
        "assets/minecraft/models/item/firework_star.json": {
            "parent": "item/generated", "textures": {"layer0": "item/firework_star", "layer1": "item/firework_star_overlay"}},
        "assets/minecraft/models/item/stone.json": {"parent": "block/stone"},
        "assets/minecraft/models/block/stone.json": {**CUBE, "textures": {"all": "block/stone"}},
        "assets/minecraft/textures/item/firework_star.png": png((60, 60, 60, 255)),
        "assets/minecraft/textures/item/firework_star_overlay.png": png((255, 255, 255, 255), (16, 16)),
        "assets/minecraft/textures/block/stone.png": png((128, 128, 128, 255)),
        "assets/minecraft/textures/entity/zombie/zombie.png": png((0, 0, 0, 255)),
    }) as archive:
        extract_assets(archive, target, only_minecraft=True)


class OverlayTest(unittest.TestCase):
    def test_format_ranges(self) -> None:
        entries = overlay_entries({"overlays": {"entries": [
            {"directory": "a", "formats": [34, 46]},
            {"directory": "b", "formats": {"min_inclusive": 42, "max_inclusive": 46}},
            {"directory": "c", "min_format": [46, 0], "max_format": [69, 0]},
            {"directory": "d", "formats": 18},
            {"directory": "Bad Dir", "formats": 18},
            {"formats": 18},
        ]}})
        self.assertEqual(["a", "b", "c", "d"], [e["directory"] for e in entries])
        self.assertEqual([], overlays_for(entries, 15))
        self.assertEqual(["d"], overlays_for(entries, 18))
        self.assertEqual(["a"], overlays_for(entries, 34))
        self.assertEqual(["c", "b", "a"], overlays_for(entries, 46))  # later entries win
        self.assertEqual(["c"], overlays_for(entries, 69.0))
        self.assertEqual([], overlays_for(entries, None))

    def test_pack_format_of_the_game(self) -> None:
        with zip_bytes({"version.json": {"pack_version": {"resource": 46, "data": 61}}}) as archive:
            self.assertEqual(46.0, client_pack_format(archive))
        with zip_bytes({"version.json": {"pack_version": {"resource_major": 69, "resource_minor": 0}}}) as archive:
            self.assertEqual(69.0, client_pack_format(archive))
        with zip_bytes({}) as archive:
            self.assertIsNone(client_pack_format(archive))
        self.assertEqual(34.0, pack_format_of("1.21.1", None))
        self.assertIsNone(pack_format_of("9.9", None))

    def test_pack_keeps_its_own_folders_and_overlays(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "pack"
            with furniture_pack() as archive:
                extract_assets(archive, root, only_minecraft=False)
            with zipfile.ZipFile(root / "textures.zip") as textures:
                self.assertIn("assets/minecraft/textures/nw/wood.png", textures.namelist())
            self.assertFalse((root / "shaders.zip").exists())
            self.assertTrue((root / "overlays" / "overlay_itemmodel" / "items.zip").is_file())
            self.assertFalse((root.parent / "evil").exists())
            self.assertEqual([root], pack_roots(root, 34))
            self.assertEqual([root / "overlays" / "overlay_itemmodel", root], pack_roots(root, 46))


class RenderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        base = Path(self.directory.name)
        self.pack = base / "pack"
        with furniture_pack() as archive:
            extract_assets(archive, self.pack, only_minecraft=False)
        self.vanilla = base / "vanilla"
        vanilla(self.vanilla)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def renderer(self, pack_format: float) -> IconRenderer:
        return IconRenderer(AssetLayers(pack_roots(self.pack, pack_format) + [self.vanilla]))

    @staticmethod
    def image(data: bytes):
        from PIL import Image

        return Image.open(io.BytesIO(data)).convert("RGBA")

    def test_items_the_pack_does_not_change_use_vanilla(self) -> None:
        for pack_format in (34, 46):
            renderer = self.renderer(pack_format)
            self.assertIsNotNone(renderer.render("minecraft:stone"))
        plain = self.image(IconRenderer(AssetLayers([self.vanilla])).render("minecraft:firework_star"))
        # the overlay layer is tinted grey like the game does
        self.assertEqual((138, 138, 138, 255), plain.getpixel((32, 32)))

    def test_custom_model_data_furniture_before_and_after_1_21_4(self) -> None:
        old = self.renderer(34)
        self.assertEqual("item/nw/chair", old.model_reference("minecraft:firework_star", 5001, None))
        chair = self.image(old.render("minecraft:firework_star", 5001))
        self.assertEqual(0, chair.getpixel((1, 1))[3])          # a 3D model, corners empty
        top, left, right = chair.getpixel((32, 14)), chair.getpixel((18, 40)), chair.getpixel((46, 40))
        self.assertGreater(top[0], left[0])
        self.assertGreater(left[0], right[0])                   # left side lighter than the right
        new = self.renderer(46)
        found = pick_model(new.layers.json("minecraft", "items/firework_star.json")["model"], 5001)
        self.assertEqual("item/nw/chair", found[0])
        self.assertIsNotNone(new.render("minecraft:firework_star", 5001))
        self.assertEqual("item/firework_star", new.model_reference("minecraft:firework_star", 4000, None))

    def test_tints(self) -> None:
        self.assertEqual(0x0000FF, tint_color({"type": "constant", "value": -16776961}, None))
        self.assertEqual(0xA06540, tint_color({"type": "dye", "default": -6265536}, None))
        self.assertEqual(0x123456, tint_color({"type": "dye", "default": -6265536}, 0x123456))
        self.assertEqual(0x0000FF, tint_color(255, None))
        self.assertIsNone(tint_color("x", None))
        star = self.image(IconRenderer(AssetLayers([self.vanilla])).render("minecraft:firework_star", None, None, 0xFF0000))
        self.assertEqual((255, 0, 0, 255), star.getpixel((32, 32)))

    def test_element_rotation_and_bad_models_do_not_crash(self) -> None:
        from module_mcwebsite.inventory.icons.elements import render_elements

        texture = self.renderer(34).layers.texture("minecraft:block/stone")
        elements = [
            {"from": [0, 0, 8], "to": [16, 16, 8], "rotation": {"origin": [8, 8, 8], "axis": "y", "angle": 45, "rescale": True},
             "faces": {"north": {"texture": "#x", "uv": [16, 0, 0, 16], "rotation": 90}, "south": {"texture": "#x"}}},
            {"from": "bad"}, "bad", {"faces": {"up": {"texture": "#x", "tintindex": 0}}},
            {"from": [4, 4, 4], "to": [4, 4, 4], "faces": {"up": {"texture": "#x"}}},
        ]
        image = render_elements(elements, lambda ref: texture, {"rotation": "bad"}, {0: 0x00FF00})
        self.assertEqual((64, 64), image.size)
        self.assertIsNone(render_elements([], lambda ref: texture, None, {}))


class OptionsTest(unittest.TestCase):
    def test_extra_resource_packs(self) -> None:
        raw = load_yaml(EXAMPLE)
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self.assertEqual((), WebsiteOptions.from_config(raw, base, base).extra_pack_urls)
            raw["inventory"]["extra_resource_packs"] = ["https://example.com/a.zip"]
            self.assertEqual(("https://example.com/a.zip",), WebsiteOptions.from_config(raw, base, base).extra_pack_urls)
            for bad in (["file:///etc/passwd"], "https://x/a.zip", [1]):
                raw["inventory"]["extra_resource_packs"] = bad
                with self.assertRaises(ValueError):
                    WebsiteOptions.from_config(raw, base, base)

    def test_url_pack_without_sha1_is_fetched_again_daily(self) -> None:
        url = "https://example.com/a.zip"
        self.assertEqual(url_pack(url, "", 0).key, url_pack(url, "", 3600).key)
        self.assertNotEqual(url_pack(url, "", 0).key, url_pack(url, "", 86400).key)
        self.assertEqual(url_pack(url, "a" * 40, 0).key, url_pack(url, "a" * 40, 86400).key)


if __name__ == "__main__":
    unittest.main()
