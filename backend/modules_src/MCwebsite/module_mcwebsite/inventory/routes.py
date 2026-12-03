"""/api/inventory and /api/icon."""
from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from aiohttp import web

from ..core.http import (
    ITEM_ID,
    LOGGER,
    PLAYER_NAME,
    ROMAN,
    ApiError,
)
from ..core.records import rank
from .icons.download import ItemAssets


class InventoryRoutes:
    """/api/inventory and /api/icon."""

    def _assets_for(self, overview: dict[str, Any]) -> ItemAssets:
        """The icon set for one server's version and resource pack (servers of
        a network may differ); its download starts in the background."""
        pack = overview.get("resourcePack") or {}
        url, sha1 = str(pack.get("url", "") or ""), str(pack.get("sha1", "") or "")
        override = self.options.resource_pack_url
        if override.casefold() == "none":
            url, sha1 = "", ""
        elif override:
            url, sha1 = override, ""
        version = str(overview.get("minecraftVersion", "") or "")
        key = hashlib.sha1(f"{version}|{url}|{sha1}".encode()).hexdigest()[:12]
        assets = self.asset_sets.get(key)
        if assets is None:
            assets = self.asset_sets[key] = self.assets_factory()
        if not assets.ready() or assets.version != version:
            task = asyncio.create_task(assets.prepare(version, url, sha1))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        assets.key = key
        return assets

    def _decorate(self, items: Any, assets: ItemAssets | None) -> list[dict[str, Any]]:
        result = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not ITEM_ID.fullmatch(str(item.get("id", ""))):
                continue
            entry = dict(item)
            entry["label"] = item.get("name") or (assets.item_name if assets else (lambda i: i.split(":")[-1]))(item["id"])
            enchantments = []
            for enchantment in item.get("enchantments") or []:
                if not isinstance(enchantment, dict):
                    continue
                ns, _, path = str(enchantment.get("id", "")).partition(":")
                level = int(enchantment.get("level", 1) or 1)
                name = (assets.name if assets else (lambda k: None))(f"enchantment.{ns}.{path}") or path
                enchantments.append(f"{name} {ROMAN[level] if 0 < level < len(ROMAN) else level}")
            entry["enchantmentNames"] = enchantments
            result.append(entry)
        return result

    async def inventory(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        target = request.query.get("player", "").strip() or session.name
        if not PLAYER_NAME.fullmatch(target):
            raise ApiError(400, "玩家名无效")
        if target.casefold() != session.name.casefold() and rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 可以查看别人的背包")
        server = self.server_for(request.query.get("server") or None)
        overview = await self._overview_data(server)
        assets = self._assets_for(overview[1]) if overview is not None else None
        data = await self._request(server["serverId"], "web.inventory", {"player": target})
        if target.casefold() != session.name.casefold():
            LOGGER.info("%s 在网页查看了 %s 在 %s 的背包", session.name, target, server["serverId"])
            self.store.audit(session.name, session.role, "inventory.view", target=target,
                             server=server["serverId"], ip=self.client_ip(request))
        result = {k: v for k, v in data.items() if k not in {"inventory", "enderChest"}}
        result["server"] = {"id": server["serverId"], "name": server["displayName"]}
        result["inventory"] = self._decorate(data.get("inventory"), assets)
        result["enderChest"] = self._decorate(data.get("enderChest"), assets)
        result["assets"] = {**assets.info(), "key": assets.key} if assets else {"status": "失败", "error": "服务器没有响应"}
        return web.json_response(result)

    async def icon(self, request: web.Request) -> web.StreamResponse:
        self._require(request, player=True)
        item_id = request.query.get("id", "")
        model = request.query.get("model") or None
        if not ITEM_ID.fullmatch(item_id) or (model is not None and not ITEM_ID.fullmatch(model)):
            raise ApiError(400, "物品无效")
        try:
            cmd = float(request.query["cmd"]) if "cmd" in request.query else None
            color = int(request.query["color"]) if "color" in request.query else None
        except ValueError as error:
            raise ApiError(400, "物品无效") from error
        assets = self.asset_sets.get(request.query.get("set", ""))
        if assets is None or not assets.ready():
            raise ApiError(503, "物品材质还在准备中")
        data = await asyncio.to_thread(assets.icon, item_id, cmd, model, color)
        if data is None:
            raise ApiError(404, "没有这个物品的材质")
        return web.Response(body=data, content_type="image/png",
                            headers={"Cache-Control": "private, max-age=3600"})
