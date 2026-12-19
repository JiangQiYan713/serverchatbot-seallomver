"""FakeMinecraft: what module_MCserver's "minecraft" service offers, answered from config_fake.yml.

Console: ``fake`` (status), ``fake join <server> <player>``, ``fake quit <server> <player>``,
``fake up <server>`` / ``fake down <server>`` (connect / disconnect a server)."""
from __future__ import annotations

import time
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

PLUGIN_VERSION = "2.11.0"
FEATURES = ["bridge_policy", "module_request", "jcoin", "jcoin_commands", "social", "web_register", "web_perf"]


class FakeRequestError(Exception):
    pass


class FakeMinecraft:
    RequestError = FakeRequestError

    def __init__(self, config: dict[str, Any]):
        self.passwords = {str(k).casefold(): (str(k), str(v)) for k, v in (config.get("players") or {}).items()}
        self.table: list[dict[str, Any]] = []
        for raw in config.get("servers") or []:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            self.table.append({
                "id": str(raw["id"]), "name": str(raw.get("name") or raw["id"]),
                "plugins": {str(k): (None if v is None else str(v)) for k, v in (raw.get("plugins") or {}).items()},
                "online": set(str(p) for p in raw.get("online_players") or []),
                "ops": {str(p).casefold() for p in raw.get("ops") or []},
                "connected": raw.get("online", True) is not False, "lastSeen": raw.get("last_seen")})
        self.commands: list[tuple[str, dict[str, Any]]] = []

    # ------------------------------------------------------------ servers
    def _server(self, server_id: str) -> dict[str, Any]:
        server = next((s for s in self.table if s["id"] == server_id), None)
        if server is None or not server["connected"]:
            raise FakeRequestError(f"服务器 {server_id} 没有连接（fake）")
        return server

    def servers(self) -> list[dict[str, Any]]:
        return [{"serverId": s["id"], "displayName": s["name"], "pluginVersion": PLUGIN_VERSION, "platform": "Paper",
                 "features": list(FEATURES), "integrations": dict(s["plugins"]), "address": "127.0.0.1",
                 "role": "server", "proxiedBy": None, "relayGroup": "main"}
                for s in self.table if s["connected"]]

    def known_servers(self) -> list[dict[str, Any]]:
        return [{"serverId": s["id"], "displayName": s["name"], "online": s["connected"], "enabled": True,
                 "lastSeen": None if s["connected"] else s["lastSeen"], "relayGroup": "main", "role": "server",
                 "proxiedBy": None} for s in self.table]

    def networks(self) -> list[dict[str, Any]]:
        return []

    def groups(self) -> list[dict[str, Any]]:
        return [{"id": "main", "name": "main", "matrix": True, "servers": [s["id"] for s in self.table]}]

    def group_name(self, group_id: str) -> str:
        return group_id

    def rename_group(self, group_id: str, name: str) -> None:
        raise ValueError("fake：互通组不能改名")

    def player_bindings(self, player_name: str) -> list[dict[str, Any]]:
        return []

    def binding_for_player(self, server_id: str, player_name: str) -> str | None:
        return None

    def player_name_for(self, matrix_id: str) -> str | None:
        return None

    def register_ingame_command(self, name: str, handler: Any) -> None: ...
    def unregister_ingame_command(self, name: str) -> None: ...
    def add_event_listener(self, prefix: str, callback: Any) -> None: ...
    def remove_event_listener(self, prefix: str, callback: Any = None) -> None: ...
    async def broadcast(self, group: str, sender_name: str, body: str) -> None: ...
    async def tell_server(self, server_id: str, sender_name: str, body: str) -> None: ...

    # ------------------------------------------------------------ requests
    def _player(self, name: str) -> tuple[bool, str]:
        known = self.passwords.get(name.casefold())
        return (True, known[0]) if known else (False, name)

    def _people(self) -> list[str]:
        return [name for name, _pw in self.passwords.values()] + [f"Player{i}" for i in range(20)]

    async def request(self, server_id: str, action: str, data: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
        server = self._server(server_id)
        plugins = server["plugins"]
        name = str(data.get("player", ""))
        found, proper = self._player(name)
        online = proper in server["online"]
        if action == "web.auth":
            return {"registered": found, "valid": found and self.passwords[name.casefold()][1] == data.get("password")}
        if action == "web.player":
            result: dict[str, Any] = {"found": found, "name": proper, "uuid": f"fake-{proper.casefold()}", "online": online,
                                      "op": name.casefold() in server["ops"], "firstPlayed": 1, "lastPlayed": 2,
                                      "world": "world" if online else None}
            if "placeholders" in data:
                wanted = data["placeholders"]
                items = wanted.items() if isinstance(wanted, dict) else ((p, p) for p in wanted)
                result["placeholders"] = {k: ("12" if online and plugins.get("PlaceholderAPI") else v) for k, v in items}
                result["placeholderSource"] = "online" if online else "offline"
            return result
        if action == "web.overview":
            return {"players": [{"name": p, "op": p.casefold() in server["ops"], "world": "world", "pingMs": 5}
                                for p in sorted(server["online"])],
                    "onlineCount": len(server["online"]), "maxPlayers": 20, "minecraftVersion": "1.21.4", "tps": 20.0}
        if action == "web.plugins":
            return {"server": "Paper 1.21.4 (fake)", "minecraftVersion": "1.21.4", "plugins": [
                {"name": "MatrixChatBridge", "version": PLUGIN_VERSION, "enabled": True},
                *({"name": k, "version": v, "enabled": True} for k, v in plugins.items() if v)]}
        if action == "web.groups":
            if not plugins.get("LuckPerms"):
                return {"installed": False}
            return {"installed": True, "found": found, "primary": "default", "groups": [{"name": "default", "displayName": "玩家"}]}
        if action == "web.skin.current":
            return {"found": False}
        if action == "web.inventory":
            if not online and not plugins.get("OpenInv"):
                return {"name": proper, "available": False, "online": False}
            return {"name": proper, "available": True, "online": online, "source": "online" if online else "openinv",
                    "selectedSlot": 0, "inventory": [{"slot": 0, "id": "minecraft:diamond_sword", "count": 1},
                                                     {"slot": 1, "id": "minecraft:stone", "count": 64}], "enderChest": []}
        if action in ("web.leaderboards", "web.leaderboard.page"):
            if not plugins.get("ajLeaderboards"):
                raise FakeRequestError("服务器没有安装 ajLeaderboards")
            people = self._people()
            rows = [{"position": i + 1, "name": people[i], "score": 1000 - i * 37, "pretty": f"{1000 - i * 37:,}"}
                    for i in range(len(people))]
            if action == "web.leaderboard.page":
                offset, limit = int(data.get("offset", 0)), int(data.get("limit", 10))
                return {"board": data.get("board"), "type": data.get("type"), "rows": rows[offset:offset + limit],
                        "hasMore": offset + limit < len(rows)}
            me = next((r for r in rows if r["name"].casefold() == name.casefold()), None)
            return {"type": data.get("type", "alltime"), "plugin": plugins["ajLeaderboards"], "boards": [
                {"board": "statistic_time_played", "top": rows[:int(data.get("top", 10))], "me": me}]}
        if action == "web.perf":
            wave = (time.time() // 60) % 10
            return {"tps": 20 - wave * 0.1, "mspt": 20 + wave, "cpuProcess": 10 + wave * 2, "cpuSystem": 30 + wave,
                    "cores": 4, "memUsedMb": 2048 + wave * 64, "memMaxMb": 4096, "entities": 300 + wave * 10,
                    "chunks": 600, "players": len(server["online"]), "pingAvg": 30 + wave, "pingMax": 60 + wave * 3,
                    "diskUsedGb": 50.0, "diskTotalGb": 200.0, "worldsGb": 3.5}
        if action == "web.parkour":
            if not plugins.get("Parkour"):
                raise FakeRequestError("服务器没有安装 Parkour")
            people = self._people()
            rows = [{"position": i + 1, "name": people[i], "score": 60000 + i * 1500,
                     "pretty": f"{(60000 + i * 1500) // 60000}:{(60000 + i * 1500) % 60000 / 1000:06.3f}", "deaths": i % 4}
                    for i in range(12)]
            if data.get("course"):
                offset, limit = int(data.get("offset", 0)), int(data.get("limit", 10))
                return {"plugin": plugins["Parkour"], "course": data["course"], "rows": rows[offset:offset + limit],
                        "hasMore": offset + limit < len(rows)}
            me = next((r for r in rows if r["name"].casefold() == name.casefold()), None)
            return {"plugin": plugins["Parkour"], "total": 1,
                    "boards": [{"board": "tower", "top": rows[:int(data.get("top", 10))], **({"me": me} if me else {})}]}
        if action == "jcoin.check":
            values = {p: "20" for p in data.get("placeholders") or []} if plugins.get("PlaceholderAPI") else {}
            boards = {f"{b['board']}|{b['type']}": 40000 for b in data.get("boards") or []} if plugins.get("ajLeaderboards") else {}
            return {"operators": sorted(server["ops"]), "events": [],
                    "players": [{"name": p, "placeholders": values, "boards": boards} for p in sorted(server["online"])]}
        if action == "jcoin.sync":
            return {"operators": sorted(server["ops"])}
        if action == "jcoin.notify":
            return {"delivered": str(data.get("player")) in server["online"]}
        if action == "jcoin.commands":
            here = str(data.get("player")) in server["online"]
            if data.get("online") and not here:
                return {"online": False, "ran": 0}
            self.commands.append((server_id, data))
            return {"online": here, "ran": len(data.get("commands") or [])}
        if action == "social.say":
            return {"players": len(server["online"])}
        if action == "social.tell":
            return {"delivered": str(data.get("to")) in server["online"]}
        if action == "social.enable":
            return {"online": sorted(server["online"])}
        if action == "web.register.rules":
            return {"enabled": False, "reason": "fake 服务器不开放注册"}
        raise FakeRequestError(f"fake 不支持 {action}")


class FakeModule(BridgeModule):
    def __init__(self, context: ModuleContext, fake: FakeMinecraft):
        super().__init__(context)
        self.fake = fake
        context.provide("minecraft", fake)
        context.console_command("fake", self._console, "fake [join|quit <服务器> <玩家> | up|down <服务器>]  假服务器（调试）")

    async def start(self) -> None:
        self.context.logger.warning("--fake module 已启用：网页里的服务器和玩家都是假的（只用于调试）。")

    async def stop(self) -> None:
        return None

    async def _console(self, args: str) -> None:
        words = args.split()
        table = {s["id"]: s for s in self.fake.table}
        if len(words) == 3 and words[0] in ("join", "quit") and words[1] in table:
            (table[words[1]]["online"].add if words[0] == "join" else table[words[1]]["online"].discard)(words[2])
        elif len(words) == 2 and words[0] in ("up", "down") and words[1] in table:
            table[words[1]]["connected"] = words[0] == "up"
            if words[0] == "down":
                table[words[1]]["lastSeen"] = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
        elif words:
            self.context.logger.info("用法：fake / fake join|quit <服务器> <玩家> / fake up|down <服务器>")
            return
        for s in self.fake.table:
            self.context.logger.info("%s（%s）%s 在线：%s", s["name"], s["id"], "已连接" if s["connected"] else "未连接",
                                     "、".join(sorted(s["online"])) or "无")


def setup(context: ModuleContext) -> FakeModule:
    if context.service("minecraft") is not None:
        raise ModuleError("已经有 module_MCserver（真实的游戏服务器），fake 不启用")
    return FakeModule(context, FakeMinecraft(context.config or {}))
