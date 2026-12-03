"""ItemAssets: downloads the vanilla client and the server pack, renders and caches icons."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import shutil
import time
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

import aiohttp

from app.network import RouteSessions, read_limited

from .layers import AssetError, AssetLayers, _split, extract_assets, write_member
from .render import IconRenderer

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite")


VERSION_MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


RESOURCES = "https://resources.download.minecraft.net"


MAX_CLIENT_BYTES = 120 * 1024 * 1024


MAX_JSON_BYTES = 32 * 1024 * 1024


COMPLETE = ".complete"


class ItemAssets:
    """Downloads and caches the texture layers; renders icons on demand."""

    def __init__(self, root: Path, http: RouteSessions, *, vanilla: bool, pack_max_bytes: int):
        self.root = root
        self.http = http
        self.vanilla_enabled = vanilla
        self.pack_max_bytes = pack_max_bytes
        self.version = ""
        self.pack_key = ""
        self.key = ""  # set by the web app: which (version, pack) this set is
        self.status = "未开始"
        self.error = ""
        self._lock = asyncio.Lock()
        self._renderer: IconRenderer | None = None
        self._icons: OrderedDict[str, bytes | None] = OrderedDict()
        self._names: dict[str, str] = {}

    # The download runs in the background; requests never wait for it.
    async def prepare(self, version: str, pack_url: str, pack_sha1: str) -> None:
        if self._lock.locked():
            return
        async with self._lock:
            try:
                changed = False
                if self.vanilla_enabled and version and version != self.version:
                    await self._ensure_vanilla(version)
                    self.version = version
                    changed = True
                key = hashlib.sha1((pack_url + "|" + pack_sha1).encode()).hexdigest()[:16] if pack_url else ""
                if key != self.pack_key:
                    if pack_url:
                        await self._ensure_pack(pack_url, pack_sha1, key)
                    self.pack_key = key
                    changed = True
                if changed or self._renderer is None:
                    self._reset()
                self.status = "就绪"
                self.error = ""
            except Exception as error:
                self.status = "失败"
                self.error = str(error) or type(error).__name__
                LOGGER.warning("物品材质准备失败：%s", self.error)

    def _reset(self) -> None:
        roots = []
        if self.pack_key:
            roots.append(self.root / f"pack-{self.pack_key}")
        if self.version:
            roots.append(self.root / f"vanilla-{self.version}")
        if self._renderer is not None:
            self._renderer.layers.close()
        self._renderer = IconRenderer(AssetLayers(roots))
        self._icons.clear()
        self._names = {}
        for lang in ("en_us", "zh_cn"):
            data = self._renderer.layers.read("minecraft", f"lang/{lang}.json")
            try:
                self._names.update(json.loads(data.decode("utf-8")) if data else {})
            except (UnicodeDecodeError, ValueError):
                pass

    def ready(self) -> bool:
        return self._renderer is not None

    def info(self) -> dict[str, Any]:
        return {"status": self.status, "error": self.error, "version": self.version,
                "resourcePack": bool(self.pack_key)}

    def name(self, key: str) -> str | None:
        return self._names.get(key)

    def item_name(self, item_id: str) -> str:
        ns, path = _split(item_id)
        return self._names.get(f"item.{ns}.{path}") or self._names.get(f"block.{ns}.{path}") or path

    def icon(self, item_id: str, cmd: float | None, item_model: str | None, color: int | None) -> bytes | None:
        if self._renderer is None:
            return None
        key = f"{item_id}|{cmd}|{item_model}|{color}"
        if key in self._icons:
            self._icons.move_to_end(key)
            return self._icons[key]
        try:
            data = self._renderer.render(item_id, cmd, item_model, color)
        except Exception:
            LOGGER.exception("渲染物品图标 %s 失败", item_id)
            data = None
        self._icons[key] = data
        while len(self._icons) > 2048:
            self._icons.popitem(last=False)
        return data

    async def _get_json(self, url: str) -> Any:
        async def fetch(session: Any) -> Any:
            async with session.get(url) as response:
                if response.status != 200:
                    raise AssetError(f"{url} 返回 HTTP {response.status}")
                data = await read_limited(response, MAX_JSON_BYTES)
                if data is None:
                    raise AssetError(f"{url} 过大")
                return json.loads(data)

        return await self.http.request(fetch)

    async def _get_bytes(self, url: str, limit: int) -> bytes:
        async def fetch(session: Any) -> bytes:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=900, sock_read=120)) as response:
                if response.status != 200:
                    raise AssetError(f"下载失败：HTTP {response.status}")
                if response.content_length and response.content_length > limit:
                    raise AssetError("文件过大")
                data = await read_limited(response, limit)
                if data is None:
                    raise AssetError("文件过大")
                return data

        return await self.http.request(fetch)

    async def _ensure_vanilla(self, version: str) -> None:
        target = self.root / f"vanilla-{version}"
        if (target / COMPLETE).is_file() and (target / "textures.zip").is_file():
            return
        self.status = f"正在下载 Minecraft {version} 原版材质"
        LOGGER.info("%s（只提取物品和方块的材质与模型）……", self.status)
        manifest = await self._get_json(VERSION_MANIFEST)
        entry = next((v for v in manifest.get("versions", []) if v.get("id") == version), None)
        if entry is None:
            raise AssetError(f"Mojang 版本列表里没有 {version}")
        details = await self._get_json(entry["url"])
        client = (details.get("downloads") or {}).get("client") or {}
        data = await self._get_bytes(client["url"], MAX_CLIENT_BYTES)
        if client.get("sha1") and hashlib.sha1(data).hexdigest() != client["sha1"]:
            raise AssetError("客户端 jar 的 SHA-1 校验失败")
        temporary = self.root / f".tmp-vanilla-{version}"
        shutil.rmtree(temporary, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            count = await asyncio.to_thread(extract_assets, archive, temporary, only_minecraft=True)
        index_url = (details.get("assetIndex") or {}).get("url")
        if index_url:
            index = await self._get_json(index_url)
            item = (index.get("objects") or {}).get("minecraft/lang/zh_cn.json")
            if item and isinstance(item.get("hash"), str):
                digest = item["hash"]
                lang = await self._get_bytes(f"{RESOURCES}/{digest[:2]}/{digest}", 8 * 1024 * 1024)
                if hashlib.sha1(lang).hexdigest() == digest:
                    writers: dict[str, zipfile.ZipFile] = {}
                    write_member(writers, temporary, "assets/minecraft/lang/zh_cn.json", lang)
                    for writer in writers.values():
                        writer.close()
        (temporary / COMPLETE).write_text(str(time.time()), encoding="utf-8")
        shutil.rmtree(target, ignore_errors=True)
        temporary.rename(target)
        LOGGER.info("Minecraft %s 原版材质已就绪（%d 个文件）", version, count)

    async def _ensure_pack(self, url: str, sha1: str, key: str) -> None:
        target = self.root / f"pack-{key}"
        if (target / COMPLETE).is_file() and any(target.glob("*.zip")):
            return
        self.status = "正在下载服务器资源包"
        LOGGER.info("正在下载服务器资源包 %s ……", url)
        data = await self._get_bytes(url, self.pack_max_bytes)
        if sha1 and len(sha1) == 40 and hashlib.sha1(data).hexdigest() != sha1.lower():
            raise AssetError("服务器资源包的 SHA-1 与 server.properties 中的 resource-pack-sha1 不一致")
        temporary = self.root / f".tmp-pack-{key}"
        shutil.rmtree(temporary, ignore_errors=True)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                count = await asyncio.to_thread(extract_assets, archive, temporary, only_minecraft=False)
        except zipfile.BadZipFile as error:
            raise AssetError("服务器资源包不是有效的 zip") from error
        (temporary / COMPLETE).write_text(url, encoding="utf-8")
        shutil.rmtree(target, ignore_errors=True)
        temporary.rename(target)
        LOGGER.info("服务器资源包已就绪（%d 个文件）", count)
        for old in self.root.glob("pack-*"):
            if old != target:
                shutil.rmtree(old, ignore_errors=True)
