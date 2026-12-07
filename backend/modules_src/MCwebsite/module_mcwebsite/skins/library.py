"""The skin library, stored by the website (website.db), shared by all players.

Since 1.5 the library no longer lives in SkinsRestorer (whose storage the
public API cannot list, and whose internals changed): players upload PNG
files or their copies here, download any entry or save it into their own
copies, and apply a copy to the game servers they choose (skins/routes.py).

Uploaders can only ask for their entries to be deleted; OP / owner approve
(delete) or reject the request, and may delete any entry.

The first time the library starts (and whenever OP / owner ask), it imports
every registered player's skin: the names come from AuthMe on the
authentication server, the skins from what SkinsRestorer has stored on the
skin server (no Mojang lookups), each into the library and, for players who
have no copies yet, as their first copy.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import OrderedDict
from typing import Any

from aiohttp import web

from ..core.http import LOGGER, MAX_SKIN_BYTES, TRUSTED_SKIN, ApiError
from ..core.records import VARIANTS, Session, rank

TEXTURE_HASH = re.compile(r"[0-9a-f]{32,128}")
TEXTURE_CACHE = 512
NAME_BATCH = 200
SKIN_BATCH = 50
DOWNLOADS = 4
IMPORT_RETRY_SECONDS = 60


class ServerSkinRoutes:
    """/api/skin-library…"""

    # ------------------------------------------------------------ helpers

    def _library_session(self, request: web.Request) -> Session:
        session = self._require(request, player=True)
        if not self.options.server_skin_library:
            raise ApiError(404, "本站未开放皮肤库")
        return session

    def _skin_servers(self) -> list[dict[str, Any]]:
        return self.data_servers("SkinsRestorer")

    @staticmethod
    def _library_name(value: Any) -> str:
        name = " ".join(str(value or "").split())
        if not 2 <= len(name) <= 32 or any(ord(c) < 32 for c in name):
            raise ApiError(400, "名称需要 2–32 个字符")
        return name

    def _entry(self, request: web.Request) -> dict[str, Any]:
        entry = self.store.library_entry(int(request.match_info["id"]))
        if entry is None:
            raise ApiError(404, "皮肤库里没有这个皮肤")
        return entry

    def _add_to_library(self, session: Session, ip: str, name: str, variant: str, png: bytes, **extra: Any) -> int:
        manager = rank(session.role) >= rank("op")
        limit = self.options.library_per_player
        if not manager and limit and self.store.library_count_by(session.name) >= limit:
            raise ApiError(409, f"每人最多上传 {limit} 个皮肤到皮肤库")
        same = self.store.library_by_sha(hashlib.sha256(png).hexdigest())
        if same is not None:
            raise ApiError(409, f"皮肤库里的“{same['name']}”与它的内容完全相同")
        if self.store.library_name_taken(name):
            raise ApiError(409, f"皮肤库里已经有名为“{name}”的皮肤")
        entry_id = self.store.add_library_skin(name, session.name, variant, png, **extra)
        self.store.audit(session.name, session.role, "skin.library.add", ip=ip, detail={"name": name})
        return entry_id

    # ------------------------------------------------------------ listing

    async def list_library(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        manager = rank(session.role) >= rank("op")
        me = session.name.casefold()
        saved = {copy["sha256"]: copy["label"] for copy in self.store.skins(session.name)}
        entries = []
        for row in self.store.library_entries():
            mine = row["uploader"] == me
            entries.append({
                "id": row["id"], "name": row["name"], "variant": row["variant"], "uploader": row["uploader"],
                "source": row["source"], "created": int(row["created"] * 1000), "mine": mine,
                "deleteRequested": bool(row["delete_requested"]),
                "deleteReason": row["delete_reason"] if manager or mine else "",
                "canDelete": manager, "canRequest": mine and not manager,
                "savedAs": saved.get(row["sha256"]),
            })
        state = json.loads(self.store.library_state("import") or "null")
        return web.json_response({
            "entries": entries, "manager": manager,
            "pending": self.store.pending_library_requests() if manager else 0,
            "limit": None if manager else self.options.library_per_player,
            "uploaded": self.store.library_count_by(session.name),
            "import": state if manager else None,
        })

    async def library_file(self, request: web.Request) -> web.StreamResponse:
        self._library_session(request)
        entry = self._entry(request)
        headers = {"Cache-Control": "private, max-age=86400"}
        if request.query.get("download"):
            safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", entry["name"]).strip("_") or f"skin-{entry['id']}"
            headers["Content-Disposition"] = f"attachment; filename=\"{safe}.png\""
        return web.Response(body=bytes(entry["png"]), content_type="image/png", headers=headers)

    # ------------------------------------------------------------ adding

    async def upload_library(self, request: web.Request) -> web.StreamResponse:
        """A PNG file (body) with ?name=&variant= → a new library entry."""
        session = await self._refresh_role(self._library_session(request))
        body = await request.read()
        if not body or len(body) > MAX_SKIN_BYTES:
            raise ApiError(413, f"皮肤文件不能超过 {MAX_SKIN_BYTES // 1024} KB")
        png = self._clean_png(body)
        variant = request.query.get("variant", "classic")
        if variant not in VARIANTS:
            raise ApiError(400, "模型只能是 classic 或 slim")
        entry_id = self._add_to_library(session, self.client_ip(request), self._library_name(request.query.get("name")),
                                        variant, png)
        return web.json_response({"ok": True, "id": entry_id})

    async def library_from_copy(self, request: web.Request) -> web.StreamResponse:
        """{copy, name}: one of my copies → a new library entry."""
        session = await self._refresh_role(self._library_session(request))
        data = await self._json(request)
        try:
            copy_id = int(data.get("copy"))
        except (TypeError, ValueError) as error:
            raise ApiError(400, "请选择一个皮肤副本") from error
        found = self.store.skin_png(session.name, copy_id)
        if found is None:
            raise ApiError(404, "没有这个皮肤副本")
        value, signature = self.store.skin_texture(session.name, copy_id)
        entry_id = self._add_to_library(session, self.client_ip(request), self._library_name(data.get("name")),
                                        found[1], found[0], value=value, signature=signature)
        LOGGER.info("%s 把皮肤副本 %d 上传到皮肤库", session.name, copy_id)
        return web.json_response({"ok": True, "id": entry_id})

    async def save_library(self, request: web.Request) -> web.StreamResponse:
        """A library entry → a new copy of mine."""
        session = self._library_session(request)
        entry = self._entry(request)
        if self._integrations().get("SkinsRestorer"):
            await self._skin_library(session)  # copy one first, as on every first visit
        copies = self.store.skins(session.name)
        if len(copies) >= self.options.max_skin_copies:
            raise ApiError(409, f"最多保存 {self.options.max_skin_copies} 个皮肤副本，请先删除一些")
        same = next((c for c in copies if c["sha256"] == entry["sha256"]), None)
        if same is not None:
            raise ApiError(409, f"副本“{same['label']}”已经是这个皮肤")
        copy_id = self.store.add_skin(session.name, entry["name"][:32], entry["variant"], bytes(entry["png"]),
                                      texture_url=entry["texture_url"], value=entry["texture_value"],
                                      signature=entry["texture_signature"])
        return web.json_response({"ok": True, "id": copy_id})

    # ------------------------------------------------------------ deleting

    async def delete_library(self, request: web.Request) -> web.StreamResponse:
        """{reason?}: OP / owner delete; the uploader asks for deletion."""
        session = await self._refresh_role(self._library_session(request))
        entry = self._entry(request)
        data = await self._json(request) if request.can_read_body else {}
        if rank(session.role) >= rank("op"):
            self.store.delete_library_skin(entry["id"])
            self.store.audit(session.name, session.role, "skin.library.delete", target=entry["uploader"],
                             ip=self.client_ip(request), detail={"name": entry["name"]})
            return web.json_response({"ok": True, "deleted": True})
        if entry["uploader"] != session.name.casefold():
            raise ApiError(403, "只能申请删除自己上传的皮肤")
        reason = str(data.get("reason", "")).strip()[:200]
        self.store.request_library_delete(entry["id"], reason)
        self.store.audit(session.name, session.role, "skin.library.request", ip=self.client_ip(request),
                         detail={"name": entry["name"], "reason": reason})
        return web.json_response({"ok": True, "requested": True})

    async def reject_library_request(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        if rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 和 owner 可以处理删除申请")
        entry = self._entry(request)
        self.store.clear_library_request(entry["id"])
        self.store.audit(session.name, session.role, "skin.library.reject", target=entry["uploader"],
                         ip=self.client_ip(request), detail={"name": entry["name"]})
        return web.json_response({"ok": True})

    # ------------------------------------------------------------ importing players' skins

    async def start_library_import(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._library_session(request))
        if rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 和 owner 可以导入")
        if self._import_task is not None and not self._import_task.done():
            raise ApiError(409, "正在导入，请稍候")
        self.store.audit(session.name, session.role, "skin.library.import", ip=self.client_ip(request))
        self._import_task = asyncio.create_task(self.import_library())
        return web.json_response({"ok": True})

    async def library_import_loop(self) -> None:
        """Runs the first import once a server with SkinsRestorer is connected."""
        if not self.options.server_skin_library:
            return
        while self.store.library_state("import") is None:
            if self._skin_servers():
                self._import_task = asyncio.create_task(self.import_library())
                await asyncio.shield(self._import_task)
                return
            await asyncio.sleep(IMPORT_RETRY_SECONDS)

    def _save_import_state(self, state: dict[str, Any]) -> None:
        self.store.set_library_state("import", json.dumps(state, ensure_ascii=False))

    async def import_library(self) -> dict[str, Any]:
        state: dict[str, Any] = {"status": "running", "started": int(time.time() * 1000), "players": 0,
                                 "found": 0, "added": 0, "copies": 0, "source": "", "error": ""}
        self._save_import_state(state)
        try:
            await self._import(state)
            state["status"] = "done"
        except Exception as error:  # noqa: BLE001 - recorded for OP / owner to see
            state["status"] = "failed"
            state["error"] = getattr(error, "message", "") or str(error) or type(error).__name__
            LOGGER.warning("导入玩家皮肤失败：%s", state["error"])
        state["finished"] = int(time.time() * 1000)
        self._save_import_state(state)
        LOGGER.info("皮肤库导入完成：%d 个玩家，%d 个有 SkinsRestorer 皮肤，新增 %d 个库条目、%d 个副本",
                    state["players"], state["found"], state["added"], state["copies"])
        return state

    async def _import(self, state: dict[str, Any]) -> None:
        skin_server = self._skin_server()
        name_server = self.auth_server() or skin_server
        names: list[str] = []
        offset = 0
        while True:
            page = await self._request(name_server["serverId"], "web.authme.names",
                                       {"offset": offset, "limit": NAME_BATCH}, timeout=60)
            batch = [str(n) for n in page.get("names") or [] if isinstance(n, str)]
            names += batch
            state["source"] = str(page.get("source", ""))
            offset += NAME_BATCH
            if not batch or offset >= int(page.get("total", 0) or 0):
                break
        state["players"] = len(names)
        self._save_import_state(state)
        downloads = asyncio.Semaphore(DOWNLOADS)
        for start in range(0, len(names), SKIN_BATCH):
            answer = await self._request(skin_server["serverId"], "web.skin.of",
                                         {"names": names[start:start + SKIN_BATCH]}, timeout=120)
            found = [s for s in answer.get("skins") or [] if isinstance(s, dict) and s.get("found")]
            state["found"] += len(found)
            # Download in parallel, then store in name order (the first player
            # with a skin names the library entry when several share it).
            pngs = await asyncio.gather(*(self._import_download(item, downloads) for item in found))
            for item, png in zip(found, pngs):
                if png is not None:
                    self._import_store(item, png, state)
            self._save_import_state(state)

    async def _import_download(self, item: dict[str, Any], downloads: asyncio.Semaphore) -> bytes | None:
        url = str(item.get("url", ""))
        if not TRUSTED_SKIN.fullmatch(url) or not re.fullmatch(r"[A-Za-z0-9_]{1,16}", str(item.get("name", ""))):
            return None
        async with downloads:
            png = await self._texture_png(url.rsplit("/", 1)[-1])
        if png is None:
            return None
        try:
            return self._clean_png(png)
        except ApiError:
            return None

    def _import_store(self, item: dict[str, Any], png: bytes, state: dict[str, Any]) -> None:
        player = str(item["name"])
        url = str(item.get("url", ""))
        variant = "slim" if item.get("variant") == "slim" else "classic"
        value, signature = str(item.get("value", "")), str(item.get("signature", ""))
        if self.store.library_by_sha(hashlib.sha256(png).hexdigest()) is None:
            name, number = player, 2
            while self.store.library_name_taken(name):
                name, number = f"{player}-{number}", number + 1
            self.store.add_library_skin(name, player, variant, png, source="import", texture_url=url,
                                        value=value, signature=signature)
            state["added"] += 1
        if not self.store.skin_library_initialized(player):
            label = self._label(item.get("skin"), "当前皮肤")
            self.store.add_skin(player, label, variant, png, active=True, texture_url=url,
                                value=value, signature=signature)
            self.store.mark_skin_library(player)
            state["copies"] += 1

    # ------------------------------------------------------------ textures

    async def _texture_png(self, digest: str) -> bytes | None:
        """A textures.minecraft.net texture, cached in data_MCwebsite/skin-cache/."""
        if not TEXTURE_HASH.fullmatch(digest):
            return None
        cache: OrderedDict[str, bytes] = self._texture_cache
        if digest in cache:
            cache.move_to_end(digest)
            return cache[digest]
        folder = self.web_root.parent / "skin-cache"
        path = folder / f"{digest}.png"
        if path.is_file():
            png = path.read_bytes()
        else:
            png = await self._download_png(f"https://textures.minecraft.net/texture/{digest}")
            if png is None:
                return None
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
        cache[digest] = png
        while len(cache) > TEXTURE_CACHE:
            cache.popitem(last=False)
        return png
