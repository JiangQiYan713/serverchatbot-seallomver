"""The website extension: the 材质包托管 widget (elevated owners only) and the public downloads.

/api/ext/resourcepack/…  (owner)
    POST upload?folder=ID          a zip (streamed to disk) → {pack}
    PUT  pack/<id>  {name?, folder?}    rename / move (folder null = top level)
    DELETE pack/<id>
    POST folder {name, parent?} · PUT folder/<id> {name?, parent?} · DELETE folder/<id> (its contents move up)
/pub/resourcepack/<sha1>.zip   (no login: the Minecraft client) — the same URL always serves the same bytes,
    so it may be cached for a year (Cloudflare does cache .zip)
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from .packs import PackError, inspect, properties_lines

NAME = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,120}")
SHA1_ZIP = re.compile(r"([0-9a-f]{40})\.zip")


class PackWeb:
    name = "resourcepack"
    script = "resourcepack.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "resourcepack_hosting", "title": "材质包托管", "tier": "owner",
         "description": "上传资源包 zip（可以多个，按文件夹分类）：sha1、下载直链、server.properties 的写法，一键复制",
         "min_w": 3, "min_h": 4, "w": 8, "h": 6,
         "dependencies": {"modules": ["MCwebsite", "resourcepack"], "plugins": []}},
    ]

    def __init__(self, module: Any):
        self.module = module
        self.upload_max_bytes = module.options.max_file_mb * 1024 * 1024
        self.upload_dir = module.pack_dir

    @property
    def store(self):
        return self.module.store

    def _error(self, status: int, message: str) -> Exception:
        return self.module.context.service("website").Error(status, message)

    def _audit(self, viewer: Any, action: str, detail: dict[str, Any]) -> None:
        website = self.module.context.service("website")
        try:
            website.audit(viewer, action, detail=detail)
        except (AssertionError, AttributeError):      # module_MCwebsite without these audit types
            pass

    # ------------------------------------------------------------ widget

    def _view(self, row: dict[str, Any]) -> dict[str, Any]:
        path = f"/pub/resourcepack/{row['sha1']}.zip"
        base = self.module.options.public_url
        return {"id": row["id"], "name": row["name"], "sha1": row["sha1"], "size": row["size"], "folder": row["folder"],
                "uploaded": int(row["uploaded"] * 1000), "uploader": row["uploader"], "packFormat": row["pack_format"],
                "description": row["description"], "warnings": [w for w in row["warnings"].split("\n") if w],
                "downloads": row["downloads"], "lastDownload": int(row["last_download"] * 1000), "path": path,
                **({"url": base + path, "properties": properties_lines(base + path, row["sha1"])} if base else {})}

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        if not viewer.is_owner:
            raise self._error(403, "只有已提权的 owner 可以管理材质包")
        return {"packs": [self._view(r) for r in self.store.packs()], "folders": self.store.folders(),
                "maxFile": self.upload_max_bytes, "publicUrl": self.module.options.public_url}

    # ------------------------------------------------------------ API

    def _name(self, raw: Any) -> str:
        name = " ".join(str(raw or "").split())
        if not NAME.fullmatch(name):
            raise self._error(400, "名称不能为空，最多 120 个字，不能有 \\ / : * ? \" < > |")
        return name

    def _folder_id(self, raw: Any) -> int | None:
        if raw in (None, "", "null", 0, "0"):
            return None
        try:
            folder = int(raw)
        except (TypeError, ValueError) as error:
            raise self._error(400, "文件夹无效") from error
        if self.store.folder(folder) is None:
            raise self._error(404, "没有这个文件夹")
        return folder

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        if not viewer.is_owner:
            raise self._error(403, "只有已提权的 owner 可以管理材质包")
        parts = [p for p in path.split("/") if p]
        if parts == ["upload"] and method == "POST":
            return await self._upload(viewer, data, query)
        if len(parts) == 2 and parts[0] == "pack" and parts[1].isdigit():
            pack = self.store.pack(int(parts[1]))
            if pack is None:
                raise self._error(404, "没有这个材质包")
            if method == "PUT":
                name = self._name(data["name"]) if "name" in data else None
                folder = self._folder_id(data.get("folder")) if "folder" in data else ...
                self.store.update_pack(pack["id"], name=name, folder=folder)
                self._audit(viewer, "resourcepack.edit", {"pack": pack["name"], "sha1": pack["sha1"],
                                                          **({"name": name} if name else {}),
                                                          **({"folder": folder} if folder is not ... else {})})
                return {"pack": self._view(self.store.pack(pack["id"]))}
            if method == "DELETE":
                unused = self.store.delete_pack(pack["id"])
                if unused:
                    (self.module.pack_dir / f"{unused}.zip").unlink(missing_ok=True)
                self._audit(viewer, "resourcepack.delete", {"pack": pack["name"], "sha1": pack["sha1"]})
                return {"ok": True}
        if parts == ["folder"] and method == "POST":
            folder = self.store.add_folder(self._name(data.get("name")), self._folder_id(data.get("parent")))
            return {"folder": self.store.folder(folder)}
        if len(parts) == 2 and parts[0] == "folder" and parts[1].isdigit():
            folder = self.store.folder(int(parts[1]))
            if folder is None:
                raise self._error(404, "没有这个文件夹")
            if method == "PUT":
                name = self._name(data["name"]) if "name" in data else None
                parent: Any = ...
                if "parent" in data:
                    parent = self._folder_id(data.get("parent"))
                    if parent is not None and folder["id"] in self.store.ancestors(parent):
                        raise self._error(400, "不能把文件夹移到它自己或它的子文件夹里")
                self.store.update_folder(folder["id"], name=name, parent=parent)
                return {"folder": self.store.folder(folder["id"])}
            if method == "DELETE":
                self.store.delete_folder(folder["id"])
                return {"ok": True}
        raise self._error(404, "不支持")

    async def _upload(self, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> dict[str, Any]:
        temp = data.get("_path")
        if not isinstance(temp, Path):
            raise self._error(400, "请选择 zip 文件")
        name = str(data.get("_name") or "pack.zip").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        if not name.lower().endswith(".zip"):
            raise self._error(400, "只能上传 .zip 文件")
        folder = self._folder_id(query.get("folder"))
        try:
            info = await asyncio.to_thread(inspect, temp)
        except PackError as error:
            raise self._error(400, str(error)) from error
        target = self.module.pack_dir / f"{info.sha1}.zip"
        if not target.exists():
            temp.replace(target)
        pack_id = self.store.add_pack(name=self._name(name[:-4] or "pack"), sha1=info.sha1, size=info.size, folder=folder,
                                      uploader=viewer.name, pack_format=info.pack_format, description=info.description,
                                      warnings=info.warnings)
        self._audit(viewer, "resourcepack.upload", {"pack": name, "sha1": info.sha1, "size": info.size})
        return {"pack": self._view(self.store.pack(pack_id))}

    # ------------------------------------------------------------ public

    async def public(self, path: str, ip: str) -> Any:
        match = SHA1_ZIP.fullmatch(path)
        if not match or self.store is None:
            return None
        row = self.store.by_sha1(match.group(1))
        file = self.module.pack_dir / f"{match.group(1)}.zip"
        if row is None or not file.is_file():
            return None
        self.store.downloaded(row["sha1"])
        website = self.module.context.service("website")
        return website.PublicFile(file, "application/zip", filename=f"{row['name']}.zip", cache_seconds=365 * 86400)
