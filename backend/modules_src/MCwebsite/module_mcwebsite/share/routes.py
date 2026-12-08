"""/api/share: browse and download shared files (players), upload and manage
them (OP / owner)."""
from __future__ import annotations

import hashlib
import os
import secrets
import shutil
from typing import Any
from urllib.parse import quote

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session, rank
from .files import UPLOADS, clean_name, extension, inside, parse_tag_path, unique_path
from .store import TagConflict

SORTS = {"time": "uploaded", "size": "size", "name": "title", "downloads": "downloads"}
CHUNK = 256 * 1024


class ShareRoutes:
    """Shared files."""

    # -------------------------------------------------------------- access

    def _share_viewer(self, request: web.Request) -> Session:
        if not self.options.share_enabled:
            raise ApiError(404, "本站未开放文件分享")
        session = self._require(request)
        if session.guest and not self.options.share_guest_download:
            raise ApiError(403, "游客不能下载分享文件，请用游戏账号登录")
        return session

    async def _share_manager(self, request: web.Request) -> Session:
        if not self.options.share_enabled:
            raise ApiError(404, "本站未开放文件分享")
        session = await self._refresh_role(self._require(request, player=True))
        if rank(session.role) < rank("op"):
            raise ApiError(403, "只有 OP 和 owner 可以管理分享文件")
        return session

    def _tag_view(self) -> list[dict[str, Any]]:
        return [{"id": t["id"], "name": t["name"], "parent": t["parent_id"], "files": t["files"],
                 "path": "/".join(self.store.tag_path(t["id"]))} for t in self.store.share_tags()]

    def _file_view(self, item: dict[str, Any], paths: dict[int, str]) -> dict[str, Any]:
        return {
            "id": item["id"], "title": item["title"], "description": item["description"],
            "version": item["version"], "filename": item["filename"], "ext": item["ext"], "size": item["size"],
            "sha256": item["sha256"], "uploader": item["uploader"], "uploaded": int(item["uploaded"] * 1000),
            "downloads": item["downloads"], "tag": item["tag_id"], "tagPath": paths.get(item["tag_id"], ""),
            "pinned": item.get("pinned") is not None,
        }

    # -------------------------------------------------------------- browse

    async def list_share(self, request: web.Request) -> web.StreamResponse:
        session = self._share_viewer(request)
        query = request.query
        tags = self._tag_view()
        paths = {t["id"]: t["path"] for t in tags}
        files = self.store.share_files()
        everything = files
        if query.get("tag", "").isdigit():
            wanted = self.store.tag_descendants(int(query["tag"]))
            files = [f for f in files if f["tag_id"] in wanted]
        if query.get("uploader"):
            files = [f for f in files if f["uploader"] == query["uploader"].casefold()]
        if query.get("ext"):
            files = [f for f in files if f["ext"] == query["ext"].casefold()]
        if query.get("q"):
            needle = query["q"].casefold()
            files = [f for f in files if needle in " ".join(
                (f["title"], f["description"], f["filename"], f["version"], paths.get(f["tag_id"], ""))).casefold()]
        key = SORTS.get(query.get("sort", "time"), "uploaded")
        files.sort(key=lambda f: (str(f[key]).casefold() if key == "title" else f[key]),
                   reverse=query.get("order", "desc") != "asc")
        # pinned files first (most recently pinned first), in any tag and in "全部文件", whatever the sort
        files.sort(key=lambda f: -(f.get("pinned") or 0) if f.get("pinned") is not None else 1)
        extensions: dict[str, int] = {}
        uploaders: dict[str, int] = {}
        for item in everything:
            extensions[item["ext"] or ""] = extensions.get(item["ext"] or "", 0) + 1
            uploaders[item["uploader"]] = uploaders.get(item["uploader"], 0) + 1
        return web.json_response({
            "files": [self._file_view(f, paths) for f in files], "tags": tags,
            "extensions": extensions, "uploaders": uploaders,
            "canManage": rank(session.role) >= rank("op"),
            "maxUploadBytes": self.options.share_max_bytes,
        })

    async def download_share(self, request: web.Request) -> web.StreamResponse:
        self._share_viewer(request)
        item = self.store.share_file(int(request.match_info["id"]))
        path = self.share_root / item["stored"] if item else None
        if item is None or path is None or not inside(self.share_root, path) or not path.is_file():
            raise ApiError(404, "文件不存在")
        if request.method == "GET" and "Range" not in request.headers:
            self.store.count_download(item["id"])
        return web.FileResponse(path, headers={
            "Content-Disposition": f"attachment; filename=\"download\"; filename*=UTF-8''{quote(item['filename'])}",
            "Cache-Control": "private, max-age=0",
        })

    # -------------------------------------------------------------- manage

    def _place(self, tag_id: int, filename: str):
        folder = self.share_root.joinpath(*self.store.tag_path(tag_id))
        folder.mkdir(parents=True, exist_ok=True)
        return unique_path(folder, filename)

    async def upload_share(self, request: web.Request) -> web.StreamResponse:
        session = await self._share_manager(request)
        reader = await request.multipart()
        fields: dict[str, str] = {}
        temporary = None
        filename = ""
        size = 0
        digest = hashlib.sha256()
        uploads = self.share_root / UPLOADS
        uploads.mkdir(parents=True, exist_ok=True)
        try:
            async for part in reader:
                if part.name == "file" and temporary is None:
                    filename = clean_name(part.filename or "")
                    if not filename:
                        raise ApiError(400, "文件名无效")
                    temporary = uploads / f"{secrets.token_hex(8)}.part"
                    with temporary.open("wb") as output:
                        while chunk := await part.read_chunk(CHUNK):
                            size += len(chunk)
                            if size > self.options.share_max_bytes:
                                raise ApiError(413, f"文件不能超过 {self.options.share_max_bytes // 1024 // 1024} MB")
                            digest.update(chunk)
                            output.write(chunk)
                elif part.name in {"title", "description", "version", "tag"}:
                    fields[part.name] = (await part.text())[:4000]
            if temporary is None or size == 0:
                raise ApiError(400, "请选择要上传的文件")
            description = fields.get("description", "").strip()
            if not description:
                raise ApiError(400, "请填写文件描述（用途 / 简介）")
            try:
                tag_id = self.store.ensure_tag_path(parse_tag_path(fields.get("tag", "")), session.name)
            except (ValueError, TagConflict) as error:
                raise ApiError(400, str(error)) from error
            target = self._place(tag_id, filename)
            os.replace(temporary, target)
            temporary = None
            title = fields.get("title", "").strip()[:120] or os.path.splitext(filename)[0]
            file_id = self.store.add_share_file(
                tag_id=tag_id, title=title, description=description[:2000],
                version=fields.get("version", "").strip()[:40], filename=target.name, ext=extension(filename),
                size=size, sha256=digest.hexdigest(), stored=target.relative_to(self.share_root).as_posix(),
                uploader=session.name.casefold(),
            )
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.store.audit(session.name, session.role, "share.upload", ip=self.client_ip(request),
                         detail={"file": file_id, "name": target.name, "size": size,
                                 "tag": "/".join(self.store.tag_path(tag_id))})
        return web.json_response({"ok": True, "id": file_id})

    async def edit_share(self, request: web.Request) -> web.StreamResponse:
        session = await self._share_manager(request)
        item = self.store.share_file(int(request.match_info["id"]))
        if item is None:
            raise ApiError(404, "文件不存在")
        data = await self._json(request)
        changes: dict[str, Any] = {}
        if "title" in data:
            changes["title"] = str(data["title"]).strip()[:120] or item["title"]
        if "description" in data:
            description = str(data["description"]).strip()
            if not description:
                raise ApiError(400, "文件描述不能为空")
            changes["description"] = description[:2000]
        if "version" in data:
            changes["version"] = str(data["version"]).strip()[:40]
        if "tag" in data:
            try:
                tag_id = self.store.ensure_tag_path(parse_tag_path(str(data["tag"])), session.name)
            except (ValueError, TagConflict) as error:
                raise ApiError(400, str(error)) from error
            if tag_id != item["tag_id"]:
                target = self._place(tag_id, item["filename"])
                shutil.move(str(self.share_root / item["stored"]), target)
                changes.update(tag_id=tag_id, stored=target.relative_to(self.share_root).as_posix(),
                               filename=target.name)
        if changes:
            self.store.update_share_file(item["id"], **changes)
        self.store.audit(session.name, session.role, "share.edit", ip=self.client_ip(request),
                         detail={"file": item["id"], "changes": sorted(changes)})
        return web.json_response({"ok": True})

    async def delete_share(self, request: web.Request) -> web.StreamResponse:
        session = await self._share_manager(request)
        item = self.store.share_file(int(request.match_info["id"]))
        if item is None:
            raise ApiError(404, "文件不存在")
        path = self.share_root / item["stored"]
        if inside(self.share_root, path):
            path.unlink(missing_ok=True)
        self.store.delete_share_file(item["id"])
        self.store.audit(session.name, session.role, "share.delete", ip=self.client_ip(request),
                         detail={"file": item["id"], "name": item["filename"], "title": item["title"]})
        return web.json_response({"ok": True})

    async def create_share_tag(self, request: web.Request) -> web.StreamResponse:
        session = await self._share_manager(request)
        data = await self._json(request)
        try:
            names = parse_tag_path(str(data.get("path", "")))
            tag_id = self.store.ensure_tag_path(names, session.name)
        except (ValueError, TagConflict) as error:
            raise ApiError(400, str(error)) from error
        self.share_root.joinpath(*names).mkdir(parents=True, exist_ok=True)
        self.store.audit(session.name, session.role, "share.tag", ip=self.client_ip(request),
                         detail={"create": "/".join(names)})
        return web.json_response({"ok": True, "id": tag_id})

    async def pin_share(self, request: web.Request) -> web.StreamResponse:
        """OP: {"pinned": true | false}."""
        session = await self._share_manager(request)
        item = self.store.share_file(int(request.match_info["id"]))
        if item is None:
            raise ApiError(404, "文件不存在")
        pinned = bool((await self._json(request)).get("pinned"))
        self.store.pin_share_file(item["id"], pinned)
        self.store.audit(session.name, session.role, "share.edit", ip=self.client_ip(request),
                         detail={"file": item["id"], "pinned": pinned})
        return web.json_response({"ok": True, "pinned": pinned})

    async def rename_share_tag(self, request: web.Request) -> web.StreamResponse:
        """OP: {"name": "..."}; the tag keeps its place, files and sub-tags; its folder
        under share/ is renamed too."""
        session = await self._share_manager(request)
        tag_id = int(request.match_info["id"])
        path = self.store.tag_path(tag_id)
        if not path:
            raise ApiError(404, "没有这个标签")
        try:
            names = parse_tag_path(str((await self._json(request)).get("name", "")))
        except ValueError as error:
            raise ApiError(400, str(error)) from error
        if len(names) != 1:
            raise ApiError(400, "新名称不能包含 /")
        name = names[0]
        if name == path[-1]:
            return web.json_response({"ok": True})
        old_folder = self.share_root.joinpath(*path)
        new_folder = old_folder.with_name(name)
        moved = False
        if old_folder.is_dir():
            if new_folder.exists() and new_folder.resolve() != old_folder.resolve():
                raise ApiError(409, f"文件夹“{name}”已经存在")
            try:
                os.rename(old_folder, new_folder)   # also a case-only rename on Windows
            except OSError as error:
                raise ApiError(409, f"无法重命名文件夹（可能正被其它程序占用）：{error}") from error
            moved = True
        old_prefix = "/".join(path)
        new_prefix = "/".join([*path[:-1], name])
        try:
            self.store.rename_tag(tag_id, name, old_prefix, new_prefix)
        except TagConflict as error:
            if moved:
                os.rename(new_folder, old_folder)
            raise ApiError(409, str(error)) from error
        self.store.audit(session.name, session.role, "share.tag", ip=self.client_ip(request),
                         detail={"rename": old_prefix, "to": new_prefix})
        return web.json_response({"ok": True, "path": new_prefix})

    async def delete_share_tag(self, request: web.Request) -> web.StreamResponse:
        session = await self._share_manager(request)
        tag_id = int(request.match_info["id"])
        path = self.store.tag_path(tag_id)
        problem = self.store.delete_tag(tag_id)
        if problem:
            raise ApiError(409, problem)
        folder = self.share_root.joinpath(*path)
        if path and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        self.store.audit(session.name, session.role, "share.tag", ip=self.client_ip(request),
                         detail={"delete": "/".join(path)})
        return web.json_response({"ok": True})
