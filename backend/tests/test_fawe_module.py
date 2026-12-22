"""module_FAWE 1.0.0 (2.12.0-beta.9): checking uploaded schematics (gzip / NBT limits, Sponge v2 / v3 layouts,
command content) and the website's schematic libraries (permissions, quotas, owners, silent alerts)."""
# ruff: noqa: I001
import gzip
import json
import struct
import unittest
import uuid

import tests.support  # noqa: F401 - puts the module sources on sys.path
from tests.support import module
from module_fawe import schem

import tests.test_web_roles_owner_social as social_tests


# ---------------------------------------------------------------- a small NBT writer

def _name(text):
    raw = text.encode()
    return struct.pack(">H", len(raw)) + raw


def _payload(value):
    """(type, bytes) of a Python value: int → TAG_Int, ("short", n), ("bytes", b), ("ints", [...]), str, list, dict."""
    if isinstance(value, tuple) and value[0] == "short":
        return 2, struct.pack(">h", value[1])
    if isinstance(value, tuple) and value[0] == "long":
        return 4, struct.pack(">q", value[1])
    if isinstance(value, tuple) and value[0] == "bytes":
        return 7, struct.pack(">i", len(value[1])) + value[1]
    if isinstance(value, tuple) and value[0] == "ints":
        return 11, struct.pack(">i", len(value[1])) + b"".join(struct.pack(">i", v) for v in value[1])
    if isinstance(value, float):
        return 6, struct.pack(">d", value)
    if isinstance(value, bool):
        return 1, struct.pack(">b", int(value))
    if isinstance(value, int):
        return 3, struct.pack(">i", value)
    if isinstance(value, str):
        return 8, _name(value)
    if isinstance(value, list):
        if not value:
            return 9, b"\x00" + struct.pack(">i", 0)
        parts = [_payload(v) for v in value]
        return 9, bytes([parts[0][0]]) + struct.pack(">i", len(parts)) + b"".join(p[1] for p in parts)
    if isinstance(value, dict):
        body = b""
        for key, inner in value.items():
            kind, raw = _payload(inner)
            body += bytes([kind]) + _name(key) + raw
        return 10, body + b"\x00"
    raise TypeError(value)


def nbt(root, name=""):
    return gzip.compress(b"\x0a" + _name(name) + _payload(root)[1])


def varints(values):
    out = bytearray()
    for v in values:
        while True:
            byte = v & 0x7F
            v >>= 7
            out.append(byte | (0x80 if v else 0))
            if not v:
                break
    return bytes(out)


def v3(size=(3, 2, 4), palette=None, blocks=None, origin=(100, 64, -20), offset=(-1, 0, -2), block_entities=(),
       entities=()):
    palette = palette or {"minecraft:air": 0, "minecraft:stone": 1, "minecraft:oak_planks": 2}
    w, h, length = size
    blocks = blocks if blocks is not None else [(i % 3) for i in range(w * h * length)]
    return nbt({"Schematic": {
        "Version": 3, "DataVersion": 3955, "Width": ("short", w), "Height": ("short", h), "Length": ("short", length),
        "Offset": ("ints", list(offset)),
        "Metadata": {"Name": "house", "Author": "Steve", "Date": ("long", 1_766_000_000_000),
                     "WorldEdit": {"Origin": ("ints", list(origin)), "Version": "2.16.3", "EditingPlatform": "bukkit"}},
        "Blocks": {"Palette": palette, "Data": ("bytes", varints(blocks)), "BlockEntities": list(block_entities)},
        "Biomes": {"Palette": {"minecraft:plains": 0}, "Data": ("bytes", bytes(w * h * length))},
        "Entities": list(entities)}})


def v2(size=(2, 2, 2), we_offset=(-1, 0, 0), minimum=(10, 60, 10)):
    w, h, length = size
    return nbt({"Version": 2, "DataVersion": 3465, "Width": ("short", w), "Height": ("short", h),
                "Length": ("short", length), "Offset": ("ints", list(minimum)),
                "Metadata": {"WEOffsetX": we_offset[0], "WEOffsetY": we_offset[1], "WEOffsetZ": we_offset[2],
                             "FAWEVersion": 2},
                "PaletteMax": 2, "Palette": {"minecraft:air": 0, "minecraft:glass": 1},
                "BlockData": ("bytes", varints([1] * (w * h * length))), "BlockEntities": []}, name="Schematic")


class SchemTest(unittest.TestCase):
    def test_sponge_v3_and_v2(self) -> None:
        report = schem.inspect(v3())
        self.assertEqual(("sponge-3", (3, 2, 4), 24, 3, "1.21.1"),
                         (report.format, report.size, report.volume, report.palette, report.game))
        self.assertEqual(((1, 0, 2), (100, 64, -20)), (report.origin, report.copied_at))   # origin = -Offset
        self.assertEqual({"name": "house", "author": "Steve", "date": 1_766_000_000_000, "worldedit": "2.16.3",
                          "platform": "bukkit"}, report.meta)
        self.assertEqual(([], 1), (report.danger, report.biomes))
        old = schem.inspect(v2())
        self.assertEqual(("sponge-2", (1, 0, 0), (11, 60, 10), "1.20.1"),
                         (old.format, old.origin, old.copied_at, old.game))
        self.assertEqual("约 1.21.1", schem.game_version(3956))
        self.assertEqual("1.21.4 之后", schem.game_version(9999))

    def test_refused_files(self) -> None:
        small = schem.Limits(max_file=1_000_000, max_raw=200_000, max_volume=1000, max_depth=8, max_tags=5000)
        bomb = gzip.compress(bytes(5_000_000))       # 5 MB of zeros: a few kB compressed
        self.assertLess(len(bomb), 20_000)
        with self.assertRaisesRegex(schem.SchemError, "压缩炸弹"):
            schem.inspect(bomb, small)
        with self.assertRaisesRegex(schem.SchemError, "gzip"):
            schem.inspect(b"PK\x03\x04 not gzip", small)
        with self.assertRaisesRegex(schem.SchemError, "不完整"):
            schem.inspect(v3()[:-12], small)
        deep: dict = {"x": 1}
        for _ in range(20):
            deep = {"d": deep}
        with self.assertRaisesRegex(schem.SchemError, "嵌套"):
            schem.inspect(nbt(deep), small)
        with self.assertRaisesRegex(schem.SchemError, "太大"):
            schem.inspect(v3(size=(20, 20, 20), blocks=[1] * 8000), small)
        with self.assertRaisesRegex(schem.SchemError, "长度和尺寸不符"):
            schem.inspect(v3(blocks=[1] * 5))
        many = {f"k{i}": i for i in range(6000)}
        with self.assertRaisesRegex(schem.SchemError, "标签"):
            schem.inspect(nbt(many), small)
        with self.assertRaisesRegex(schem.SchemError, "Version"):
            schem.inspect(nbt({"Foo": 1}))
        # a list that claims more elements than the file has
        broken = gzip.compress(b"\x0a\x00\x00\x09\x00\x01x\x0a\x7f\xff\xff\xff")
        with self.assertRaises(schem.SchemError):
            schem.inspect(broken)

    def test_commands_are_found(self) -> None:
        palette = {"minecraft:air": 0, "minecraft:command_block[facing=up]": 1}
        report = schem.inspect(v3(palette=palette, blocks=[1] * 24, block_entities=[
            {"Pos": ("ints", [0, 0, 0]), "Id": "minecraft:command_block", "Data": {"Command": "op Steve"}}]))
        self.assertEqual(["含有命令方块：minecraft:command_block"], report.danger)
        sign = {"Pos": ("ints", [0, 0, 0]), "Id": "minecraft:oak_sign", "Data": {"front_text": {"messages": [
            '{"text":"hi","click_event":{"action":"run_command","command":"/op Steve"}}']}}}
        report = schem.inspect(v3(block_entities=[sign], entities=[{"Id": "minecraft:command_block_minecart",
                                                                     "Pos": [0.5, 0.0, 0.5]}]))
        self.assertIn("含有命令方块矿车", report.danger)
        self.assertTrue(any("点击后执行命令" in d for d in report.danger), report.danger)
        spawner = schem.inspect(v3(palette={"minecraft:air": 0, "minecraft:spawner": 1, "minecraft:bedrock": 2}))
        self.assertEqual([], spawner.danger)
        self.assertEqual(["含有刷怪笼", "含有生存模式拿不到的方块：minecraft:bedrock"], spawner.notes)

    def test_mcedit(self) -> None:
        legacy = nbt({"Width": ("short", 2), "Height": ("short", 1), "Length": ("short", 1), "Materials": "Alpha",
                      "Blocks": ("bytes", bytes([1, 137])), "Data": ("bytes", bytes(2)), "Entities": [],
                      "TileEntities": []}, name="Schematic")
        report = schem.inspect(legacy)
        self.assertEqual(("mcedit", False, ["含有命令方块"]), (report.format, report.preview, report.danger))


# ---------------------------------------------------------------- the website

STEVE = str(uuid.UUID(int=1))
ALEX = str(uuid.UUID(int=2))


class FaweMinecraft(social_tests.SocialMinecraft):
    """survival has FAWE (per-player folders); lobby has an old plugin. Libraries live in memory."""

    def __init__(self) -> None:
        super().__init__()
        self.uuids = {"steve": STEVE, "alex": ALEX, "opal": str(uuid.UUID(int=3)), "boss": str(uuid.UUID(int=4))}
        self.libraries: dict[str, dict[str, bytes]] = {STEVE: {"old.schem": v3()}, "shared": {"spawn.schem": v3()}}
        self.perms = {"steve": {"save": True, "load": True, "list": True, "delete": False}}
        self.fawe_limit = {"sizeKb": -1, "files": -1}
        self.uploads: dict[str, dict] = {}
        self.fawe_requests: list[tuple[str, dict]] = []

    def servers(self):
        result = super().servers()
        for server in result:
            if server["serverId"] == "survival":
                server["features"] = [*server["features"], "fawe_files"]
                server["integrations"] = {**server["integrations"], "FastAsyncWorldEdit": "2.16.3"}
        return result

    def _target(self, data):
        if data.get("shared"):
            return "shared", "", False, {}
        if data.get("owner"):
            owner = data["owner"]
            name = next((n for n, u in self.uuids.items() if u == owner), "")
        else:
            name = str(data.get("player", "")).casefold()
            if name not in self.uuids:
                raise self.RequestError("该玩家从未进入过这台服务器")
            owner = self.uuids[name]
        online = name in self.online
        perms = self.perms.get(name, {}) if online else {}
        return owner, name, online, perms

    def _describe(self, data):
        owner, name, online, perms = self._target(data)
        limit = self.fawe_limit if online else {"sizeKb": -1, "files": -1}
        return owner, {"owner": "" if owner == "shared" else owner, "name": name, "online": online,
                       "permissions": {k: perms.get(k, False) for k in ("save", "load", "list", "delete")},
                       "limit": limit, "limitSource": "online" if online else "default"}

    def _usage(self, owner):
        files = self.libraries.get(owner, {})
        return {"bytes": sum(len(v) for v in files.values()), "files": len(files)}

    @staticmethod
    def _stricter(a, b):
        return b if a < 0 else a if b < 0 else min(a, b)

    async def request(self, server_id, action, data, timeout=10):
        if not action.startswith("fawe."):
            return await super().request(server_id, action, data, timeout)
        self.fawe_requests.append((action, data))
        if server_id != "survival":
            raise self.RequestError("未知请求 " + action)
        import base64
        if action == "fawe.info":
            return {"version": "2.16.3", "perPlayer": True, "folder": "plugins/FastAsyncWorldEdit/schematics",
                    "defaultLimit": {"sizeKb": -1, "files": -1}, "maxFile": 64 << 20}
        if action == "fawe.owners":
            return {"owners": [{"owner": o, "name": next((n for n, u in self.uuids.items() if u == o), ""),
                                "usage": self._usage(o)} for o in self.libraries if o != "shared"],
                    "shared": self._usage("shared")}
        if action == "fawe.write.chunk":
            upload = self.uploads[data["token"]]
            assert data["offset"] == len(upload["body"])
            upload["body"] += base64.b64decode(data["data"])
            return {"written": len(upload["body"])}
        if action == "fawe.write.abort":
            self.uploads.pop(data["token"], None)
            return {}
        owner, described = self._describe(data)
        library = self.libraries.setdefault(owner, {})
        if action == "fawe.access":
            return {**described, "usage": self._usage(owner)}
        if action == "fawe.list":
            return {**described, "files": [{"name": n, "size": len(b), "modified": 1000} for n, b in library.items()],
                    "usage": self._usage(owner)}
        if action == "fawe.read":
            body = library.get(data["name"])
            if body is None:
                raise self.RequestError("没有这个文件")
            part = body[data["offset"]:data["offset"] + 32 * 1024]
            return {"size": len(body), "offset": data["offset"], "data": base64.b64encode(part).decode(),
                    "eof": data["offset"] + len(part) >= len(body), "modified": 1000}
        if action in ("fawe.write.begin", "fawe.write.end"):
            quota = data.get("quota") or {}
            size_kb = self._stricter(described["limit"]["sizeKb"], quota.get("sizeKb", -1))
            files = self._stricter(described["limit"]["files"], quota.get("files", -1))
            name = data.get("name") or self.uploads[data["token"]]["name"]
            usage = self._usage(owner)
            count = usage["files"] + (0 if name in library else 1)
            if files >= 0 and count > files:
                raise self.RequestError(f"超出文件数限额：上传后共 {count} 个，限额 {files} 个")
            if size_kb >= 0 and usage["bytes"] + int(data.get("size", 0)) > size_kb * 1000:
                raise self.RequestError("超出容量限额")
            if action == "fawe.write.begin":
                if name in library and not data.get("overwrite"):
                    raise self.RequestError("已经有同名文件：" + name)
                token = f"t{len(self.uploads)}"
                self.uploads[token] = {"name": name, "body": b"", "owner": owner}
                return {"token": token, "chunk": 32 * 1024, "quota": {"sizeKb": size_kb, "files": files}}
            upload = self.uploads.pop(data["token"])
            import hashlib
            assert hashlib.sha256(upload["body"]).hexdigest() == data["sha256"]
            library[upload["name"]] = upload["body"]
            return {"name": upload["name"], "usage": self._usage(owner)}
        if action == "fawe.delete":
            if library.pop(data["name"], None) is None:
                raise self.RequestError("没有这个文件")
            return {"usage": self._usage(owner)}
        raise self.RequestError("未知请求 " + action)


class FaweWebTest(social_tests.Website210Test):
    for _name in [n for n in dir(social_tests.Website210Test) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.minecraft.__class__ = FaweMinecraft
        FaweMinecraft.__init__(self.minecraft)
        self.minecraft.ops_on = {"survival": {"opal", "boss"}, "lobby": {"boss"}}
        self.fawe = module(self.core, "FAWE")
        await self.fawe.start()

    async def asyncTearDown(self) -> None:
        await self.fawe.stop()
        await super().asyncTearDown()

    async def upload(self, session, data, name, expect=200, **params):
        from urllib.parse import quote, urlencode
        query = urlencode({"server": "survival", **params})
        status, body, _ = await self.raw(session, "POST", f"/api/ext/fawe/upload?{query}", data,
                                         {"Content-Type": "application/octet-stream", "X-File-Name": quote(name)})
        body = json.loads(body)
        self.assertEqual(expect, status, body)
        return body

    async def raw(self, session, method, path, data=None, headers=None):
        headers = {"X-Requested-With": "mcweb", **(headers or {})}
        async with session.request(method, self.base + path, data=data, headers=headers) as response:
            return response.status, await response.read(), response.headers

    async def test_library_upload_preview_delete(self) -> None:
        steve = await self.as_player("steve", elevate=False)
        # never seen online: the website does not know steve's FAWE permissions yet
        await self.api(steve, "GET", "/api/ext/fawe/library?server=survival", expect=403)
        self.minecraft.online.add("steve")
        library = await self.api(steve, "GET", "/api/ext/fawe/library?server=survival")
        self.assertEqual((["old.schem"], True, "online"), ([f["name"] for f in library["files"]], library["own"],
                                                           library["abilities"]["source"]))
        self.assertEqual({"sizeKb": 20_000, "files": 50}, library["webQuota"])
        # offline again: what was seen is remembered
        self.minecraft.online.discard("steve")
        library = await self.api(steve, "GET", "/api/ext/fawe/library?server=survival")
        self.assertEqual("remembered", library["abilities"]["source"])
        result = await self.upload(steve, v3(), "城堡.schem")
        self.assertEqual(("城堡.schem", "sponge-3"), (result["name"], result["report"]["format"]))
        self.assertEqual(v3(), self.minecraft.libraries[STEVE]["城堡.schem"])
        # the same file back (download and preview), and what is in it
        status, body, headers = await self.raw(steve, "GET", "/api/ext/fawe/file?server=survival&name=%E5%9F%8E%E5%A0%A1.schem&download=1")
        self.assertEqual((200, v3()), (status, body))
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        info = await self.api(steve, "GET", "/api/ext/fawe/info?server=survival&name=old.schem")
        self.assertEqual([1, 0, 2], info["report"]["origin"])
        # bad names, an old plugin, no FAWE
        await self.upload(steve, v3(), "../x.schem", expect=400)
        await self.upload(steve, v3(), "x.txt", expect=400)
        await self.api(steve, "GET", "/api/ext/fawe/library?server=lobby", expect=409)
        # deleting needs worldedit.schematic.delete
        await self.api(steve, "DELETE", "/api/ext/fawe/file?server=survival&name=old.schem", expect=403)
        self.minecraft.perms["steve"]["delete"] = True
        self.minecraft.online.add("steve")
        await self.api(steve, "DELETE", "/api/ext/fawe/file?server=survival&name=old.schem")
        self.assertNotIn("old.schem", self.minecraft.libraries[STEVE])
        # a player without FAWE permissions
        alex = await self.as_player("alex", elevate=False)
        self.minecraft.online.add("alex")
        await self.api(alex, "GET", "/api/ext/fawe/library?server=survival", expect=403)
        await self.upload(alex, v3(), "a.schem", expect=403)

    async def test_quotas_are_the_stricter_one(self) -> None:
        steve = await self.as_player("steve", elevate=False)
        self.minecraft.online.add("steve")
        boss = await self.as_player("boss")             # an owner
        await self.api(boss, "PUT", "/api/ext/fawe/quotas", {"player": "steve", "sizeKb": -1, "files": 2})
        await self.upload(steve, v3(), "a.schem")       # old.schem + a.schem = 2
        result = await self.upload(steve, v3(), "b.schem", expect=409)
        self.assertIn("文件数限额", result["error"])
        await self.upload(steve, v3(), "a.schem", overwrite=1)       # replacing does not add a file
        # FAWE's own limit is stricter than the website's: it wins
        await self.api(boss, "PUT", "/api/ext/fawe/quotas", {"player": "steve", "sizeKb": -1, "files": 10})
        self.minecraft.fawe_limit = {"sizeKb": 0, "files": -1}
        result = await self.upload(steve, v3(), "c.schem", expect=409)
        self.assertIn("容量", result["error"])
        # only owners change quotas
        await self.api(steve, "PUT", "/api/ext/fawe/quotas", {"default": {"sizeKb": -1, "files": -1}}, expect=403)
        await self.api(boss, "PUT", "/api/ext/fawe/quotas", {"default": {"sizeKb": "x", "files": 1}}, expect=400)
        admin = await self.api(boss, "GET", "/api/widget/fawe_admin")
        self.assertEqual([("steve", -1, 10)], [(q["name"], q["sizeKb"], q["files"]) for q in admin["quotas"]])

    async def test_owner_sees_every_library_and_alerts_are_silent(self) -> None:
        steve = await self.as_player("steve", elevate=False)
        self.minecraft.online.add("steve")
        # a player asking for someone else's library: refused and recorded
        await self.api(steve, "GET", f"/api/ext/fawe/library?server=survival&owner={ALEX}", expect=403)
        await self.api(steve, "GET", "/api/ext/fawe/libraries?server=survival", expect=403)
        # command blocks: refused for a player (told why), recorded for OPs; an OP of the server may upload them
        commands = v3(palette={"minecraft:air": 0, "minecraft:command_block": 1}, blocks=[1] * 24)
        result = await self.upload(steve, commands, "cmd.schem", expect=403)
        self.assertIn("命令方块", result["error"])
        self.assertNotIn("提醒", result["error"])
        bomb = gzip.compress(bytes(300 * 1024 * 1024))
        await self.upload(steve, bomb, "bomb.schem", expect=400)
        opal = await self.as_player("opal", elevate=False)      # OP of survival
        self.minecraft.uuids["opal"] = str(uuid.UUID(int=3))
        await self.upload(opal, commands, "cmd.schem")
        admin = await self.api(opal, "GET", "/api/widget/fawe_admin")
        kinds = sorted(a["kind"] for a in admin["alerts"])
        self.assertEqual(["bomb", "commands", "forged", "forged"], kinds)
        self.assertTrue(all(a["player"].casefold() == "steve" and a["server"] == "survival" for a in admin["alerts"]))
        # an OP of another server only does not see survival's alerts
        self.minecraft.ops_on["lobby"].add("lobbyop")
        lobbyop = await self.as_player("lobbyop", elevate=False)
        self.assertEqual([], (await self.api(lobbyop, "GET", "/api/widget/fawe_admin"))["alerts"])
        # OPs mark them read; only owners delete
        ids = [a["id"] for a in admin["alerts"]]
        await self.api(opal, "POST", "/api/ext/fawe/alerts/seen", {"ids": ids})
        await self.api(opal, "POST", "/api/ext/fawe/alerts/delete", {"ids": ids}, expect=403)
        boss = await self.as_player("boss")
        libraries = await self.api(boss, "GET", "/api/ext/fawe/libraries?server=survival")
        self.assertIn(STEVE, [o["owner"] for o in libraries["owners"]])
        other = await self.api(boss, "GET", f"/api/ext/fawe/library?server=survival&owner={STEVE}")
        self.assertEqual((False, "steve"), (other["own"], other["name"]))
        shared = await self.api(boss, "GET", "/api/ext/fawe/library?server=survival&owner=shared")
        self.assertEqual(["spawn.schem"], [f["name"] for f in shared["files"]])
        await self.upload(boss, v3(), "x.schem", owner="shared", expect=400)
        await self.upload(boss, v3(), "gift.schem", owner=STEVE)
        self.assertIn("gift.schem", self.minecraft.libraries[STEVE])
        status, _body, _ = await self.raw(boss, "GET", f"/api/ext/fawe/file?server=survival&owner={STEVE}&name=gift.schem&download=1")
        self.assertEqual(200, status)
        await self.api(boss, "POST", "/api/ext/fawe/alerts/delete", {"ids": ids})
        self.assertEqual([], (await self.api(boss, "GET", "/api/widget/fawe_admin"))["alerts"])
        actions = [e["action"] for e in self.web.store.audit_entries(limit=50)]
        for action in ("fawe.upload", "fawe.download", "fawe.alert"):
            self.assertIn(action, actions)

if __name__ == "__main__":
    unittest.main()
