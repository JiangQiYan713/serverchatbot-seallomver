"""/api/inventory and /api/icon."""
from __future__ import annotations

import asyncio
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


class InventoryRoutes:
    """/api/inventory and /api/icon."""

    def _start_assets(self, overview: dict[str, Any]) -> None:
        pack = overview.get("resourcePack") or {}
        url, sha1 = str(pack.get("url", "") or ""), str(pack.get("sha1", "") or "")
        override = self.options.resource_pack_url
        if override.casefold() == "none":
            url, sha1 = "", ""
        elif override:
            url, sha1 = override, ""
        version = str(overview.get("minecraftVersion", "") or "")
        task = asyncio.create_task(self.assets.prepare(version, url, sha1))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _decorate(self, items: Any) -> list[dict[str, Any]]:
        result = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict) or not ITEM_ID.fullmatch(str(item.get("id", ""))):
                continue
            entry = dict(item)
            entry["label"] = item.get("name") or self.assets.item_name(item["id"])
            enchantments = []
            for enchantment in item.get("enchantments") or []:
                if not isinstance(enchantment, dict):
                    continue
                ns, _, path = str(enchantment.get("id", "")).partition(":")
                level = int(enchantment.get("level", 1) or 1)
                name = self.assets.name(f"enchantment.{ns}.{path}") or path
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
        server = self.auth_server()
        if server is None or "module_request" not in server["features"]:
            raise ApiError(503, "MC 服务器当前没有连接")
        overview = await self._overview_data()
        if overview is not None:
            self._start_assets(overview[1])
        data = await self._request(server["serverId"], "web.inventory", {"player": target})
        if target.casefold() != session.name.casefold():
            LOGGER.info("%s 在网页查看了 %s 的背包", session.name, target)
        result = {k: v for k, v in data.items() if k not in {"inventory", "enderChest"}}
        result["inventory"] = self._decorate(data.get("inventory"))
        result["enderChest"] = self._decorate(data.get("enderChest"))
        result["assets"] = self.assets.info()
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
        if not self.assets.ready():
            raise ApiError(503, "物品材质还在准备中")
        data = await asyncio.to_thread(self.assets.icon, item_id, cmd, model, color)
        if data is None:
            raise ApiError(404, "没有这个物品的材质")
        return web.Response(body=data, content_type="image/png",
                            headers={"Cache-Control": "private, max-age=3600"})
