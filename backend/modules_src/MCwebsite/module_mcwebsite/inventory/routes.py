"""/api/inventory and /api/icon."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import time
from typing import Any

from aiohttp import web

from ..core.http import (
    ITEM_ID,
    LOGGER,
    PLAYER_NAME,
    ROMAN,
    TRUSTED_SKIN,
    ApiError,
)
from .icons.download import ItemAssets, PackSource, remove_unused_packs, url_pack
from .icons.layers import AssetError
from .icons.render import DYE_COLORS, render_head

PACK_LIST_TTL = 300
POTIONS = {"minecraft:potion", "minecraft:splash_potion", "minecraft:lingering_potion"}
BANNER = re.compile(r"minecraft:([a-z_]+)_banner")
PATTERN = re.compile(r"[a-z0-9_.-]{1,32}:[a-z0-9_/]{1,48}")
BANNER_LAYER = re.compile(r"([a-z0-9_.-]{1,32}:[a-z0-9_/]{1,48})\.([a-z_]{1,16})")
# Loom patterns that need a banner pattern item besides the dye.
PATTERN_ITEMS = {
    "flower": "minecraft:flower_banner_pattern", "creeper": "minecraft:creeper_banner_pattern",
    "skull": "minecraft:skull_banner_pattern", "mojang": "minecraft:mojang_banner_pattern",
    "globe": "minecraft:globe_banner_pattern", "piglin": "minecraft:piglin_banner_pattern",
    "flow": "minecraft:flow_banner_pattern", "guster": "minecraft:guster_banner_pattern",
    "bricks": "minecraft:field_masoned_banner_pattern", "curly_border": "minecraft:bordure_indented_banner_pattern",
}
PACK_CHUNK = 32 * 1024
SHA1 = re.compile(r"[0-9a-f]{40}")
SKIN_HASH = re.compile(r"[0-9a-f]{32,128}")


class InventoryRoutes:
    """/api/inventory and /api/icon."""

    async def _plugin_packs(self, server: dict[str, Any]) -> list[PackSource]:
        """Resource packs the plugin found on the server (ItemsAdder, Oraxen…,
        website.resource-packs), read through it chunk by chunk."""
        if not self.options.server_packs or self.options.resource_pack_url.casefold() == "none":
            return []
        cached = self._pack_lists.get(server["serverId"])
        if cached is None or time.time() - cached[0] > PACK_LIST_TTL:
            try:
                listing = await self._request(server["serverId"], "web.pack.list", {}, timeout=120)
                packs = [p for p in listing.get("packs") or [] if isinstance(p, dict)]
            except ApiError as error:
                # Plugin older than 1.4.0 (no such action), or the server is busy:
                # keep the last listing, so the icon set does not change back and forth.
                packs = cached[1] if cached is not None and error.status != 400 else []
            cached = self._pack_lists[server["serverId"]] = (time.time(), packs)
        result = []
        for pack in cached[1]:
            sha1 = str(pack.get("sha1", ""))
            if not SHA1.fullmatch(sha1):
                continue

            async def fetch(limit: int, server_id: str = server["serverId"], pack_id: int = int(pack.get("id", 0)),
                            size: int = int(pack.get("size", 0))) -> bytes:
                if size > limit:
                    raise AssetError(f"资源包超过 {limit // 1024 // 1024} MB（inventory.resource_pack_max_mb）")
                chunks, offset = [], 0
                while True:
                    chunk = await self._request(server_id, "web.pack.read",
                                                {"id": pack_id, "offset": offset, "length": PACK_CHUNK}, timeout=30)
                    data = base64.b64decode(chunk.get("data", ""))
                    chunks.append(data)
                    offset += len(data)
                    if chunk.get("eof") or not data:
                        return b"".join(chunks)
                    if offset > limit:
                        raise AssetError("资源包过大")

            label = f"{pack.get('source', '')} {pack.get('path', '')}".strip()
            result.append(PackSource(sha1[:16], label, sha1=sha1, fetch=fetch))
        return result

    async def _assets_for(self, server: dict[str, Any], overview: dict[str, Any]) -> ItemAssets:
        """The icon set for one server's version and resource packs (servers of
        a network may differ); its download starts in the background.
        Packs: server.properties (or inventory.resource_pack_url) lowest,
        then the packs plugins generate, then inventory.extra_resource_packs."""
        pack = overview.get("resourcePack") or {}
        url, sha1 = str(pack.get("url", "") or ""), str(pack.get("sha1", "") or "")
        override = self.options.resource_pack_url
        if override.casefold() == "none":
            url, sha1 = "", ""
        elif override:
            url, sha1 = override, ""
        packs = ([url_pack(url, sha1)] if url else []) + await self._plugin_packs(server)
        if override.casefold() != "none":
            packs += [url_pack(extra, "") for extra in self.options.extra_pack_urls]
        version = str(overview.get("minecraftVersion", "") or "")
        key = hashlib.sha1("|".join([version, *(p.key for p in packs)]).encode()).hexdigest()[:12]
        assets = self.asset_sets.get(key)
        if assets is None:
            assets = self.asset_sets[key] = self.assets_factory()
        if not assets.ready() or assets.game_version != version:
            task = asyncio.create_task(self._prepare_assets(assets, version, packs))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        assets.key = key
        if assets.ready() and assets.game_version == version:
            self._ready_sets[server["serverId"]] = key
            return assets
        # While a changed set (new pack, daily re-download, new version) is
        # being prepared, keep showing the previous one of the same version.
        previous = self.asset_sets.get(self._ready_sets.get(server["serverId"], ""))
        if previous is not None and previous.ready() and previous.game_version == version:
            return previous
        return assets

    async def _prepare_assets(self, assets: ItemAssets, version: str, packs: list[PackSource]) -> None:
        await assets.prepare(version, packs)
        # Drop sets nothing points at any more (keep the newest set of each server).
        keep = set(self._ready_sets.values()) | {assets.key}
        for key in [k for k, a in self.asset_sets.items() if k not in keep and a is not assets and a.ready()]:
            self.asset_sets.pop(key).close()
        used = {k for a in self.asset_sets.values() for k in a.pack_keys} | {p.key for p in packs}
        remove_unused_packs(assets.root, used)

    def _decorate(self, items: Any, assets: ItemAssets | None, depth: int = 0) -> list[dict[str, Any]]:
        result = []
        name_of = assets.name if assets else (lambda key: None)
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not ITEM_ID.fullmatch(str(item.get("id", ""))):
                continue
            entry = dict(item)
            entry["label"] = item.get("name") or self._potion_label(item, name_of) or (
                assets.item_name if assets else (lambda i: i.split(":")[-1]))(item["id"])
            enchantments = []
            for enchantment in item.get("enchantments") or []:
                if not isinstance(enchantment, dict):
                    continue
                ns, _, path = str(enchantment.get("id", "")).partition(":")
                level = int(enchantment.get("level", 1) or 1)
                name = name_of(f"enchantment.{ns}.{path}") or path
                enchantments.append(f"{name} {ROMAN[level] if 0 < level < len(ROMAN) else level}")
            entry["enchantmentNames"] = enchantments
            effects = []
            for effect in item.get("effects") or []:
                if not isinstance(effect, dict):
                    continue
                ns, _, path = str(effect.get("id", "")).partition(":")
                level = int(effect.get("amplifier", 0) or 0) + 1
                ticks = int(effect.get("duration", 0) or 0)
                text = name_of(f"effect.{ns}.{path}") or path
                if level > 1:
                    text += f" {ROMAN[level] if level < len(ROMAN) else level}"
                if ticks > 20 and ticks < 20 * 3600 * 24:
                    text += f"（{ticks // 1200}:{ticks // 20 % 60:02d}）"
                effects.append(text)
            entry["effectNames"] = effects
            entry.update(self._glint_default(item, effects))
            banner = self._banner(item, name_of, assets)
            if banner:
                entry["banner"] = banner
            skin = str(item.get("headSkin", ""))
            entry.pop("headSkin", None)
            if TRUSTED_SKIN.fullmatch(skin):
                entry["skin"] = skin.rsplit("/", 1)[-1].lower()
            if depth == 0 and isinstance(item.get("contents"), list):
                entry["contents"] = self._decorate(item["contents"], assets, 1)
            elif "contents" in entry:
                del entry["contents"]
            backpack = item.get("backpack")
            if depth == 0 and isinstance(backpack, dict):
                entry["backpack"] = {k: backpack[k] for k in ("size", "id", "error") if k in backpack}
                if isinstance(backpack.get("contents"), list):
                    entry["backpack"]["contents"] = self._decorate(backpack["contents"], assets, 1)
            result.append(entry)
        return result

    @staticmethod
    def _glint_default(item: dict[str, Any], effects: list[str]) -> dict[str, Any]:
        """Enchanted books always shimmer; potions with effects shimmer too
        (as before 1.19.4), unless the item turns the glint off."""
        if "glint" in item:
            return {}
        base = str(item["id"])
        if base == "minecraft:enchanted_book":
            return {"glint": True}
        potion = str(item.get("potion", "")).split(":")[-1]
        if base in POTIONS and (effects or potion not in {"", "water", "mundane", "thick", "awkward"}):
            return {"glint": True}
        return {}

    @staticmethod
    def _banner(item: dict[str, Any], name_of: Any, assets: ItemAssets | None) -> dict[str, Any] | None:
        """A banner's base colour and layers, with what the recipe dialog
        needs: the layer names the game shows and the items each step uses."""
        match = BANNER.fullmatch(str(item["id"]))
        if not match or match.group(1) not in DYE_COLORS:
            return None
        base = match.group(1)
        item_name = assets.item_name if assets else (lambda i: i.split(":")[-1])
        layers, names = [], {}
        for layer in item.get("patterns") or []:
            if not isinstance(layer, dict):
                continue
            pattern, colour = str(layer.get("pattern", "")), str(layer.get("color", ""))
            if not PATTERN.fullmatch(pattern) or colour not in DYE_COLORS or len(layers) >= 16:
                continue
            path = pattern.split(":", 1)[1]
            needs = PATTERN_ITEMS.get(path)
            layers.append({"pattern": pattern, "color": colour, "needs": needs,
                           "label": name_of(f"block.minecraft.banner.{path}.{colour}") or f"{path}（{colour}）"})
            for used in filter(None, (f"minecraft:{colour}_dye", needs)):
                names[used] = item_name(used)
        for used in (f"minecraft:{base}_wool", "minecraft:stick", "minecraft:crafting_table", "minecraft:loom"):
            names[used] = item_name(used)
        return {"base": base, "layers": layers, "names": names}

    @staticmethod
    def _potion_label(item: dict[str, Any], name_of: Any) -> str | None:
        potion = str(item.get("potion", ""))
        if not potion or ":" not in potion:
            return None
        base = str(item["id"]).split(":")[-1]
        effect = potion.split(":")[-1].removeprefix("long_").removeprefix("strong_")
        return name_of(f"item.minecraft.{base}.effect.{effect}")

    async def inventory(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        target = request.query.get("player", "").strip() or session.name
        if not PLAYER_NAME.fullmatch(target):
            raise ApiError(400, "玩家名无效")
        server = self.server_for(request.query.get("server") or None)
        shared = target.casefold() != session.name.casefold() and not session.server_op(server["serverId"]) \
            and not session.guest and self.website_api.inventory_shared(target, session.name, server["serverId"])
        if target.casefold() != session.name.casefold() and not session.server_op(server["serverId"]) and not shared:
            raise ApiError(403, f"只有 {server['displayName']} 的 OP 可以查看别人在这台服务器上的背包")
        overview = await self._overview_data(server)
        assets = await self._assets_for(server, overview[1]) if overview is not None else None
        data = await self._request(server["serverId"], "web.inventory", {"player": target})
        if target.casefold() != session.name.casefold() and not shared:   # shared: shown on the owner's profile
            LOGGER.info("%s 在网页查看了 %s 在 %s 的背包", session.name, target, server["serverId"])
            self.store.audit(session.name, session.role, "inventory.view", target=target,
                             server=server["serverId"], ip=self.client_ip(request))
        result = {k: v for k, v in data.items() if k not in {"inventory", "enderChest"}}
        result["server"] = {"id": server["serverId"], "name": server["displayName"]}
        result["inventory"] = self._decorate(data.get("inventory"), assets)
        result["enderChest"] = self._decorate(data.get("enderChest"), assets)
        result["assets"] = {**assets.info(), "key": assets.key} if assets else {"status": "失败", "error": "服务器没有响应"}
        result["slimefun"] = bool(server["integrations"].get("Slimefun"))
        return web.json_response(result)

    async def icon(self, request: web.Request) -> web.StreamResponse:
        self._require(request, player=True)
        skin = request.query.get("skin", "")
        if skin:  # a player head with its own skin
            if not SKIN_HASH.fullmatch(skin):
                raise ApiError(400, "物品无效")
            png = await self._texture_png(skin)
            data = await asyncio.to_thread(render_head, png) if png else None
            if data is None:
                raise ApiError(404, "无法读取这个头颅的皮肤")
            return web.Response(body=data, content_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
        item_id = request.query.get("id", "")
        model = request.query.get("model") or None
        if not ITEM_ID.fullmatch(item_id) or (model is not None and not ITEM_ID.fullmatch(model)):
            raise ApiError(400, "物品无效")
        try:
            cmd = float(request.query["cmd"]) if "cmd" in request.query else None
            color = int(request.query["color"]) if "color" in request.query else None
        except ValueError as error:
            raise ApiError(400, "物品无效") from error
        banner = []
        for layer in filter(None, request.query.get("banner", "").split(",")):
            found = BANNER_LAYER.fullmatch(layer)
            if not found or found.group(2) not in DYE_COLORS or len(banner) >= 16:
                raise ApiError(400, "物品无效")
            banner.append((found.group(1), found.group(2)))
        assets = self.asset_sets.get(request.query.get("set", ""))
        if assets is None or not assets.ready():
            raise ApiError(503, "物品材质还在准备中")
        data = await asyncio.to_thread(assets.icon, item_id, cmd, model, color, tuple(banner))
        if data is None:
            raise ApiError(404, "没有这个物品的材质")
        return web.Response(body=data, content_type="image/png",
                            headers={"Cache-Control": "private, max-age=3600"})
