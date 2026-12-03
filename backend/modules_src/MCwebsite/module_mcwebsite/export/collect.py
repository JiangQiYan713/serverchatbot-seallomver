"""Gathers one player's own data into a staging folder, step by step.

Every file written is recorded with where it came from (server, plugin
request or website table, time), so the package explains itself
(MANIFEST.json / 说明.txt, written by pack.py).

Contents (chosen by the player):
    account       account info as each server sees it, Matrix bindings
    placeholders  the configured PlaceholderAPI values, per server
    inventory     inventory and ender chest, per server
    files         the player's data files, per server: playerdata/<uuid>.dat
                  (NBT), stats/<uuid>.json, advancements/<uuid>.json
    skins         the skin library copies (PNG)
    website       widget settings, custom CSS, own login records and own
                  sensitive-operation records
Formats: json (always), csv for tables, txt human-readable summaries.
"""
from __future__ import annotations

import asyncio
import base64
import csv
import hashlib
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

CONTENTS = {
    "account": "账号信息与 Matrix 绑定（每台服务器）",
    "placeholders": "PlaceholderAPI 变量（每台服务器）",
    "inventory": "背包与末影箱（每台服务器）",
    "files": "玩家存档文件：playerdata .dat、统计、进度（每台服务器）",
    "skins": "皮肤库副本（PNG）",
    "website": "网页设置、自定义 CSS、登录记录、敏感操作记录",
}
FORMATS = {"json": "JSON（程序可读，始终包含）", "csv": "CSV 表格（可用 Excel 打开）", "txt": "TXT 文字说明"}
FILE_CHUNK = 32 * 1024
SAFE_PART = re.compile(r"[^0-9A-Za-z_.\-一-鿿]+")


def safe_part(text: str) -> str:
    return SAFE_PART.sub("_", text).strip("._")[:60] or "_"


@dataclass
class Step:
    label: str
    run: Callable[[], Awaitable[None]]


@dataclass
class Collected:
    files: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class Collector:
    def __init__(self, app: Any, name: str, uuid: str, staging: Path, contents: list[str],
                 formats: list[str], delay: float):
        self.app = app
        self.name = name
        self.uuid = uuid
        self.staging = staging
        self.contents = contents
        self.formats = set(formats) | {"json"}
        self.delay = delay
        self.result = Collected()

    # ------------------------------------------------------------ writing

    def write(self, path: str, data: bytes, source: dict[str, Any]) -> None:
        target = self.staging / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self.result.files.append({
            "path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "source": {**source, "collected": datetime.now().isoformat(timespec="seconds")},
        })

    def write_json(self, path: str, value: Any, source: dict[str, Any]) -> None:
        self.write(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"), source)

    def write_table(self, path: str, rows: list[dict[str, Any]], columns: list[str],
                    source: dict[str, Any]) -> None:
        if "csv" not in self.formats:
            return
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _cell(row.get(key)) for key in columns})
        # UTF-8 with BOM so Excel shows Chinese correctly.
        self.write(path, "﻿".encode() + buffer.getvalue().encode("utf-8"), source)

    def write_text(self, path: str, lines: list[str], source: dict[str, Any]) -> None:
        if "txt" in self.formats:
            self.write(path, ("\r\n".join(lines) + "\r\n").encode("utf-8"), source)

    async def pause(self) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)  # keep the load on the game servers low

    # -------------------------------------------------------------- steps

    def steps(self) -> list[Step]:
        servers = self.app.data_servers()
        steps: list[Step] = []
        for server in servers:
            folder = f"servers/{safe_part(server['serverId'])}"
            if "account" in self.contents or "placeholders" in self.contents:
                steps.append(Step(f"{server['displayName']}：账号信息与变量",
                                  lambda s=server, f=folder: self._account(s, f)))
            if "inventory" in self.contents:
                steps.append(Step(f"{server['displayName']}：背包", lambda s=server, f=folder: self._inventory(s, f)))
            if "files" in self.contents:
                steps.append(Step(f"{server['displayName']}：存档文件", lambda s=server, f=folder: self._files(s, f)))
        if "skins" in self.contents:
            steps.append(Step("皮肤库", self._skins))
        if "website" in self.contents:
            steps.append(Step("网页数据", self._website))
        return steps

    def _source(self, server: dict[str, Any], action: str) -> dict[str, Any]:
        return {"type": "plugin", "server": server["serverId"], "serverName": server["displayName"],
                "plugin": "MatrixChatBridge " + str(server.get("pluginVersion", "")), "request": action}

    async def _request(self, server: dict[str, Any], action: str, data: dict[str, Any]) -> dict[str, Any] | None:
        try:
            return await self.app._request(server["serverId"], action, {"player": self.name, **data}, timeout=20)
        except Exception as error:  # one server failing must not end the export
            self.result.warnings.append(f"{server['displayName']}：{action} 失败（{getattr(error, 'message', error)}）")
            return None
        finally:
            await self.pause()

    async def _account(self, server: dict[str, Any], folder: str) -> None:
        placeholders = self.app._placeholders_for(server) if "placeholders" in self.contents else {}
        info = await self._request(server, "web.player", {"placeholders": placeholders} if placeholders else {})
        if info is None:
            return
        api = self.app.minecraft()
        source = self._source(server, "web.player")
        if "account" in self.contents:
            account = {k: info.get(k) for k in ("name", "uuid", "found", "online", "op", "offlineAccount",
                                                "firstPlayed", "lastPlayed", "world")}
            account["matrixId"] = api.binding_for_player(server["serverId"], self.name) if api else None
            self.write_json(f"{folder}/account.json", account,
                            {**source, "note": "matrixId 来自后台 module_MCserver 的绑定数据"})
            self.write_text(f"{folder}/account.txt", [
                f"服务器：{server['displayName']}（{server['serverId']}）",
                f"游戏名：{account['name']}", f"UUID：{account['uuid']}",
                f"OP：{'是' if account['op'] else '否'}", f"Matrix 绑定：{account['matrixId'] or '未绑定'}",
                f"首次进服：{_time(account['firstPlayed'])}", f"最近在线：{_time(account['lastPlayed'])}",
            ], source)
        if placeholders:
            values = info.get("placeholders") or {}
            rows = [{"name": key, "placeholder": template, "value": values.get(key, "")}
                    for key, template in placeholders.items()]
            note = {"placeholderSource": info.get("placeholderSource", "")}
            self.write_json(f"{folder}/placeholders.json", {"values": rows, **note}, {**source, **note})
            self.write_table(f"{folder}/placeholders.csv", rows, ["name", "placeholder", "value"], source)

    async def _inventory(self, server: dict[str, Any], folder: str) -> None:
        data = await self._request(server, "web.inventory", {})
        if data is None:
            return
        source = self._source(server, "web.inventory")
        if not data.get("available"):
            self.result.warnings.append(f"{server['displayName']}：背包不可用（{data.get('reason', '')}）")
            return
        self.write_json(f"{folder}/inventory.json", data, {**source, "via": data.get("source", "")})
        rows = []
        for where, items in (("背包", data.get("inventory") or []), ("末影箱", data.get("enderChest") or [])):
            for item in items:
                rows.append({
                    "where": where, "slot": item.get("slot"), "id": item.get("id"), "count": item.get("count"),
                    "name": item.get("name", ""), "lore": " / ".join(item.get("lore") or []),
                    "enchantments": " ".join(f"{e.get('id')}:{e.get('level')}" for e in item.get("enchantments") or []),
                    "damage": item.get("damage", ""), "customModelData": item.get("customModelData", ""),
                })
        self.write_table(f"{folder}/inventory.csv", rows,
                         ["where", "slot", "id", "count", "name", "lore", "enchantments", "damage", "customModelData"],
                         source)

    async def _files(self, server: dict[str, Any], folder: str) -> None:
        listing = await self._request(server, "web.files.list", {})
        if listing is None:
            return
        for entry in listing.get("files") or []:
            kind, name = str(entry.get("kind", "")), safe_part(str(entry.get("name", "")))
            chunks, offset = [], 0
            while True:
                chunk = await self._request(server, "web.files.read",
                                            {"kind": kind, "offset": offset, "length": FILE_CHUNK})
                if chunk is None:
                    break
                data = base64.b64decode(chunk.get("data", ""))
                chunks.append(data)
                offset += len(data)
                if chunk.get("eof") or not data or offset > 64 * 1024 * 1024:
                    break
            if chunk is None:
                continue
            path = f"{folder}/files/{safe_part(str(listing.get('world', 'world')))}/{safe_part(kind)}/{name}"
            self.write(path, b"".join(chunks), {
                **self._source(server, "web.files.read"), "file": entry.get("path"),
                "modified": _time(entry.get("modified")),
            })

    async def _skins(self) -> None:
        store = self.app.store
        rows = []
        for copy in store.skins(self.name):
            found = store.skin_png(self.name, copy["id"])
            if found is None:
                continue
            path = f"skins/{copy['id']}-{safe_part(copy['label'])}.png"
            self.write(path, found[0], {"type": "website", "table": "skins", "copy": copy["id"]})
            rows.append({"file": path, "label": copy["label"], "variant": copy["variant"],
                         "active": copy["active"], "created": _time(copy["created"] * 1000),
                         "mojangTexture": copy["texture_url"]})
        self.write_json("skins/skins.json", rows, {"type": "website", "table": "skins"})
        self.write_table("skins/skins.csv", rows, ["file", "label", "variant", "active", "created", "mojangTexture"],
                         {"type": "website", "table": "skins"})

    async def _website(self) -> None:
        store = self.app.store
        self.write_json("website/settings.json", store.settings(self.name), {"type": "website", "table": "accounts"})
        css = store.css(self.name)
        if css:
            self.write("website/custom.css", css.encode("utf-8"), {"type": "website", "table": "accounts"})
        logins = [{**row, "at": _time(row["at"] * 1000), "ok": bool(row["ok"])}
                  for row in store.logins_of(self.name)]
        self.write_json("website/logins.json", logins, {"type": "website", "table": "login_events"})
        self.write_table("website/logins.csv", logins, ["at", "ip", "ok"], {"type": "website", "table": "login_events"})
        audit = [{**entry, "at": _time(entry["at"] * 1000)}
                 for entry in store.audit_entries(about=self.name, limit=1000)]
        self.write_json("website/sensitive-operations.json", audit, {"type": "website", "table": "audit_log"})
        self.write_table("website/sensitive-operations.csv", audit,
                         ["at", "label", "actor", "target", "server", "ip", "ok"],
                         {"type": "website", "table": "audit_log"})


def _cell(value: Any) -> Any:
    if isinstance(value, bool):
        return "是" if value else "否"
    return "" if value is None else value


def _time(ms: Any) -> str:
    if not isinstance(ms, (int, float)) or ms <= 0:
        return ""
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S")


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")
