"""2.11.0-beta.10: block faces for module_FAWE's textured 3D preview (the server's pack over vanilla), the
IPs a player used (for module_FAWE's upload locks)."""
import io
import tempfile
import unittest
from pathlib import Path

import tests.support  # noqa: F401 - puts the module sources on sys.path
from module_mcwebsite.inventory.icons.blocks import GRASS, SIDES, BlockFaces, block_atlas
from module_mcwebsite.inventory.icons.layers import AssetLayers, extract_assets

from tests.test_web_item_icon_overlays import png, zip_bytes

CUBE = {"elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": {
    side: {"texture": f"#{side}"} for side in SIDES}}]}


class BlockAtlasTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        vanilla = Path(self.directory.name) / "v"
        pack = Path(self.directory.name) / "p"
        sides = {"up": "#top", "down": "#bottom", "north": "#side", "south": "#side", "east": "#side", "west": "#side"}
        with zip_bytes({
            "assets/minecraft/models/block/cube.json": CUBE,
            "assets/minecraft/models/block/cube_all.json": {"parent": "block/cube", "textures": {
                **{side: "#all" for side in SIDES}, "particle": "#all"}},
            "assets/minecraft/models/block/stone.json": {"parent": "block/cube_all", "textures": {"all": "block/stone"}},
            "assets/minecraft/models/block/grass_block.json": {"textures": {"top": "block/grass_block_top",
                                                                            "side": "block/grass_block_side",
                                                                            "bottom": "block/dirt"},
                "elements": [{"from": [0, 0, 0], "to": [16, 16, 16], "faces": {
                    side: ({"texture": ref, "tintindex": 0} if side == "up" else {"texture": ref})
                    for side, ref in sides.items()}}]},
            "assets/minecraft/models/block/oak_door_bottom_left.json": {"parent": "block/cube_all",
                                                                       "textures": {"all": "block/oak_door_bottom"}},
            "assets/minecraft/textures/block/stone.png": png((120, 120, 120, 255)),
            "assets/minecraft/textures/block/grass_block_top.png": png((150, 150, 150, 255)),
            "assets/minecraft/textures/block/grass_block_side.png": png((90, 140, 60, 255)),
            "assets/minecraft/textures/block/dirt.png": png((120, 80, 50, 255)),
            "assets/minecraft/textures/block/oak_door_bottom.png": png((160, 120, 60, 255)),
            "assets/minecraft/textures/block/lone.png": png((1, 2, 3, 255)),
        }) as archive:
            extract_assets(archive, vanilla, only_minecraft=True)
        with zip_bytes({"assets/minecraft/textures/block/stone.png": png((255, 0, 0, 255), (32, 32))}) as archive:
            extract_assets(archive, pack, only_minecraft=False)
        self.layers = AssetLayers([pack, vanilla])

    def tearDown(self) -> None:
        self.layers.close()
        self.directory.cleanup()

    def test_faces_tints_and_atlas(self) -> None:
        faces = BlockFaces(self.layers)
        refs, tints = faces.faces("minecraft:grass_block")
        self.assertEqual("block/grass_block_top", refs[SIDES.index("up")])
        self.assertEqual("block/dirt", refs[SIDES.index("down")])
        self.assertEqual(GRASS, tints[SIDES.index("up")])
        self.assertEqual(-1, tints[SIDES.index("north")])
        self.assertEqual(["block/oak_door_bottom"] * 6, faces.faces("minecraft:oak_door")[0])   # a variant's model
        self.assertEqual(["minecraft:block/lone"] * 6, faces.faces("minecraft:lone")[0])        # only a texture
        seen = []
        result = block_atlas(self.layers, ["minecraft:stone", "minecraft:grass_block", "minecraft:nothing"],
                             lambda done, total: seen.append((done, total)))
        self.assertEqual([(1, 3), (2, 3), (3, 3)], seen)
        self.assertEqual(["minecraft:nothing"], result["missing"])
        self.assertEqual(32, result["tile"])         # the pack's bigger texture sets the tile size
        stone = result["blocks"]["minecraft:stone"]["faces"]
        self.assertEqual(1, len(set(stone)))
        from PIL import Image
        atlas = Image.open(io.BytesIO(result["png"])).convert("RGBA")
        self.assertEqual((result["columns"] * 32, result["rows"] * 32), atlas.size)
        tile = stone[0] - 1
        x, y = (tile % result["columns"]) * 32, (tile // result["columns"]) * 32
        self.assertEqual((255, 0, 0, 255), atlas.getpixel((x + 5, y + 5)))      # the server's pack wins
        with self.assertRaises(ValueError):
            block_atlas(self.layers, ["minecraft:stone"], lambda done, total: False)


if __name__ == "__main__":
    unittest.main()
