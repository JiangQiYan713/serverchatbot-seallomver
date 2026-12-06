"""Reading a data package in the browser: the player uploads their own
package and its password; every file comes back in a form the page can
show as a tree (NBT .dat files decoded, JSON parsed, CSV as rows, text,
images). Nothing is kept: the upload is deleted when the answer is sent.
"""
from __future__ import annotations

import base64
import csv
import gzip
import io
import json
import struct
import zlib
from pathlib import Path, PurePosixPath
from typing import Any

MAX_ENTRIES = 2000
MAX_FILE = 16 * 1024 * 1024          # uncompressed, per file
MAX_TOTAL = 128 * 1024 * 1024        # uncompressed, whole package
MAX_NODES = 20000                    # per NBT / JSON tree
MAX_ARRAY = 256                      # items shown of a byte / int / long array
MAX_TEXT = 64 * 1024
MAX_IMAGE = 512 * 1024
MAX_ROWS = 200
NBT_SUFFIXES = (".dat", ".dat_old", ".nbt", ".schem", ".schematic", ".litematic")
TEXT_SUFFIXES = (".txt", ".md", ".yml", ".yaml", ".log", ".properties", ".toml", ".cfg", ".ini", ".mcmeta")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif"}


class InspectError(Exception):
    pass


class _Budget:
    def __init__(self, nodes: int = MAX_NODES):
        self.left = nodes
        self.truncated = False

    def take(self) -> bool:
        self.left -= 1
        if self.left < 0:
            self.truncated = True
            return False
        return True


# ------------------------------------------------------------------ NBT

TAG_NAMES = {1: "byte", 2: "short", 3: "int", 4: "long", 5: "float", 6: "double", 7: "byte[]",
             8: "string", 9: "list", 10: "compound", 11: "int[]", 12: "long[]"}


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.at = 0

    def take(self, count: int) -> bytes:
        if count < 0 or self.at + count > len(self.data):
            raise InspectError("NBT 数据不完整")
        chunk = self.data[self.at:self.at + count]
        self.at += count
        return chunk

    def unpack(self, fmt: str) -> Any:
        size = struct.calcsize(fmt)
        return struct.unpack(">" + fmt, self.take(size))[0]

    def string(self) -> str:
        length = self.unpack("H")
        return self.take(length).decode("utf-8", "replace")  # modified UTF-8 is close enough for display


def _long(value: int) -> Any:
    return value if abs(value) <= 2 ** 53 else str(value)


def _payload(reader: _Reader, tag: int, budget: _Budget, depth: int) -> dict[str, Any]:
    if depth > 64:
        raise InspectError("NBT 嵌套过深")
    name = TAG_NAMES.get(tag)
    if name is None:
        raise InspectError(f"未知的 NBT 标签 {tag}")
    if tag == 1:
        return {"t": name, "v": reader.unpack("b")}
    if tag == 2:
        return {"t": name, "v": reader.unpack("h")}
    if tag == 3:
        return {"t": name, "v": reader.unpack("i")}
    if tag == 4:
        return {"t": name, "v": _long(reader.unpack("q"))}
    if tag == 5:
        return {"t": name, "v": round(reader.unpack("f"), 6)}
    if tag == 6:
        return {"t": name, "v": reader.unpack("d")}
    if tag == 8:
        return {"t": name, "v": reader.string()}
    if tag in (7, 11, 12):
        count = reader.unpack("i")
        width, fmt = {7: (1, "b"), 11: (4, "i"), 12: (8, "q")}[tag]
        if count < 0 or count * width > len(reader.data):
            raise InspectError("NBT 数组长度无效")
        raw = reader.take(count * width)
        shown = min(count, MAX_ARRAY)
        values = list(struct.unpack(f">{shown}{fmt}", raw[:shown * width]))
        return {"t": name, "v": [_long(v) for v in values], "n": count}
    if tag == 9:
        item = reader.unpack("b")
        count = reader.unpack("i")
        items = []
        for _ in range(max(0, count)):
            if item == 0:
                break
            node = _payload(reader, item, budget, depth + 1)
            if budget.take():
                items.append(node)
        return {"t": name, "v": items, "n": max(0, count), "of": TAG_NAMES.get(item, "end")}
    # compound
    children: dict[str, Any] = {}
    while True:
        child = reader.unpack("b")
        if child == 0:
            break
        key = reader.string()
        node = _payload(reader, child, budget, depth + 1)
        if budget.take():
            children[key] = node
    return {"t": name, "v": children}


def read_nbt(data: bytes) -> dict[str, Any]:
    """An NBT file (gzip, zlib or uncompressed) as {"t", "v"} nodes."""
    if data[:2] == b"\x1f\x8b":
        data = _limited(gzip.GzipFile(fileobj=io.BytesIO(data)))
    elif data[:1] == b"\x78":
        try:
            decompressor = zlib.decompressobj()
            data = decompressor.decompress(data, MAX_FILE)
        except zlib.error:
            pass
    reader = _Reader(data)
    tag = reader.unpack("b")
    if tag != 10:
        raise InspectError("不是 NBT 文件（根标签不是 compound）")
    root_name = reader.string()
    budget = _Budget()
    root = _payload(reader, 10, budget, 0)
    return {"root": root_name, "tree": root, "truncated": budget.truncated}


def _limited(stream: Any) -> bytes:
    data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise InspectError("解压后超过 16 MB")
    return data


# ------------------------------------------------------------------ JSON

def _json_tree(value: Any, budget: _Budget, depth: int = 0) -> Any:
    """JSON trimmed to the node budget (the page shows it as a tree)."""
    if depth > 64 or not budget.take():
        return "…"
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if budget.left <= 0:
                budget.truncated = True
                break
            result[str(key)] = _json_tree(item, budget, depth + 1)
        return result
    if isinstance(value, list):
        result_list = []
        for item in value:
            if budget.left <= 0:
                budget.truncated = True
                break
            result_list.append(_json_tree(item, budget, depth + 1))
        return result_list
    return value


# ------------------------------------------------------------------ one file

def describe(path: str, data: bytes) -> dict[str, Any]:
    suffix = PurePosixPath(path.lower()).suffix
    name = path.lower()
    try:
        if name.endswith(NBT_SUFFIXES):
            return {"kind": "nbt", **read_nbt(data)}
        if suffix == ".json":
            budget = _Budget()
            value = _json_tree(json.loads(data.decode("utf-8-sig")), budget)
            return {"kind": "json", "value": value, "truncated": budget.truncated}
        if suffix == ".csv":
            text = data.decode("utf-8-sig", "replace")
            rows = []
            for row in csv.reader(io.StringIO(text)):
                rows.append(row[:50])
                if len(rows) > MAX_ROWS:
                    break
            return {"kind": "csv", "rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}
        if suffix in TEXT_SUFFIXES:
            return {"kind": "text", "text": data[:MAX_TEXT].decode("utf-8-sig", "replace"),
                    "truncated": len(data) > MAX_TEXT}
        if suffix in IMAGE_TYPES:
            if len(data) > MAX_IMAGE:
                return {"kind": "binary", "note": "图片太大，不在网页里预览"}
            return {"kind": "image", "data": f"data:{IMAGE_TYPES[suffix]};base64," + base64.b64encode(data).decode("ascii")}
    except (InspectError, ValueError, UnicodeDecodeError, OSError, EOFError, struct.error) as error:
        return {"kind": "error", "error": str(error) or type(error).__name__}
    try:
        text = data[:4096].decode("utf-8")
        if "\x00" not in text:
            return {"kind": "text", "text": data[:MAX_TEXT].decode("utf-8", "replace"), "truncated": len(data) > MAX_TEXT}
    except UnicodeDecodeError:
        pass
    return {"kind": "binary", "note": "二进制文件，无法在网页里显示"}


def inspect_package(path: Path, password: str) -> dict[str, Any]:
    """Every file of an (AES) zip with its decoded content."""
    import pyzipper

    try:
        archive = pyzipper.AESZipFile(path)
    except (pyzipper.BadZipFile, OSError) as error:
        raise InspectError("这不是有效的 zip 文件") from error
    with archive:
        archive.setpassword(password.encode("utf-8"))
        infos = [i for i in archive.infolist() if not i.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise InspectError(f"文件太多（超过 {MAX_ENTRIES} 个）")
        files = []
        total = 0
        for info in infos:
            entry: dict[str, Any] = {"path": info.filename.replace("\\", "/").lstrip("/"), "size": info.file_size}
            if info.file_size > MAX_FILE:
                entry.update(kind="binary", note="文件太大（超过 16 MB），不在网页里解析")
                files.append(entry)
                continue
            total += info.file_size
            if total > MAX_TOTAL:
                raise InspectError("压缩包解压后超过 128 MB")
            try:
                with archive.open(info) as stream:
                    data = stream.read(MAX_FILE + 1)
            except RuntimeError as error:  # pyzipper: bad password
                if "password" in str(error).lower() or "encrypted" in str(error).lower():
                    raise InspectError("解压密码不正确") from error
                raise InspectError(f"无法读取 {info.filename}：{error}") from error
            except (pyzipper.BadZipFile, zlib.error, OSError) as error:
                raise InspectError(f"无法读取 {info.filename}：{error}") from error
            entry.update(describe(entry["path"], data))
            files.append(entry)
    files.sort(key=lambda f: f["path"])
    return {"files": files, "count": len(files)}
