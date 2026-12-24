"""The website extension: the 生日 widget (``birthday``) and 生日管理 (``birthdays``, managers), the URLs
module_MCwebsite used (PUT / DELETE /api/birthday, /api/admin/birthdays, /api/admin/birthday-gifts…), today's
birthday for the page effect and the greeting in game."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import date
from pathlib import Path
from typing import Any

from .days import DayError, days_until, relative_day, valid_day
from .gifts import EXAMPLE, GiftError, fill, parse_commands

LOGGER = logging.getLogger("matrix_bridge.module.birthday")
_PLAYER = re.compile(r"[A-Za-z0-9_.\-]{2,32}")
CHECK_SECONDS = 60
DEPENDENCIES = {"modules": ["MCwebsite", "birthday"], "optional": ["MatrixChatBridge"]}


class BirthdayWeb:
    name = "birthday"
    script = "birthday.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "birthday", "title": "生日", "tier": "player",
         "description": "设置自己的生日；生日当天网页特效和游戏内祝福，最近过生日的玩家",
         "extras": ["op"], "min_w": 3, "min_h": 3, "w": 4, "h": 4, "dependencies": DEPENDENCIES},
        {"id": "birthdays", "title": "生日管理", "tier": "op", "area": "birthdays",
         "description": "修改所有玩家的生日、设置生日礼物（当天上线时在指定服务器执行命令）",
         "extras": ["owner"], "min_w": 4, "min_h": 4, "w": 6, "h": 6, "dependencies": DEPENDENCIES},
    ]

    def __init__(self, module: Any):
        self.module = module
        self.routes = [
            ("PUT", r"/api/birthday", self.set_birthday),
            ("DELETE", r"/api/birthday", self.delete_birthday),
            ("PUT", r"/api/admin/birthdays", self.admin_set_birthday),
            ("DELETE", r"/api/admin/birthdays", self.admin_delete_birthday),
            ("POST", r"/api/admin/birthday-gifts", self.save_gift),
            ("PUT", r"/api/admin/birthday-gifts/(?P<id>\d+)", self.save_gift),
            ("DELETE", r"/api/admin/birthday-gifts/(?P<id>\d+)", self.delete_gift),
            ("POST", r"/api/admin/birthday-gifts/(?P<id>\d+)/test", self.test_gift),
        ]

    # ------------------------------------------------------------ plumbing

    @property
    def website(self) -> Any:
        return self.module.website()

    @property
    def store(self) -> Any:
        return self.module.store

    @property
    def options(self) -> Any:
        return self.module.options

    def _error(self, status: int, message: str) -> Exception:
        return self.website.Error(status, message)

    def _today(self) -> date:
        return date.today()

    def _day(self, month: Any, day: Any) -> tuple[int, int]:
        try:
            return valid_day(month, day)
        except DayError as error:
            raise self._error(400, str(error)) from error

    def visible(self, widget_id: str, role: str) -> bool:
        return self.options.enabled

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        raise self._error(404, "不支持")

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        if widget_id == "birthdays":
            self.website.require_manage(viewer, "birthdays")
            return self._admin_widget(viewer)
        return self._widget(viewer)

    # ------------------------------------------------------------ for module_MCwebsite and module_social

    def birthday_text(self, name: str, raw: bool = False) -> str:
        """"M月D日" for a public birthday (profiles of module_social), else ""; ``raw``: also a private one."""
        entry = self.store.birthday(name) if self.options.enabled and self.store is not None else None
        if entry is None or (not entry["public"] and not raw):
            return ""
        return f"{entry['month']}月{entry['day']}日"

    def birthday_public(self, name: str) -> bool | None:
        entry = self.store.birthday(name) if self.options.enabled and self.store is not None else None
        return None if entry is None else bool(entry["public"])

    def is_birthday(self, name: str) -> bool:
        if not self.options.enabled or self.store is None:
            return False
        entry = self.store.birthday(name)
        return entry is not None and days_until(entry["month"], entry["day"], self._today()) == 0

    def visible_to(self, entry: dict[str, Any], viewer: Any) -> bool:
        """With module_social: its 隐私设置 → 谁可以看到我的生日; otherwise the public switch."""
        if entry["name_key"] == viewer.name.casefold() or viewer.is_owner:
            return True
        social = self.website.extension("social")
        check = getattr(social, "birthday_visible", None)
        if callable(check):
            try:
                return bool(check(entry["name"], "" if viewer.guest else viewer.name, bool(entry["public"])))
            except Exception:   # noqa: BLE001 - the social module stopped: fall back to the switch
                pass
        return bool(entry["public"])

    # ------------------------------------------------------------ players

    def _widget(self, viewer: Any) -> dict[str, Any]:
        today = self._today()
        options = self.options
        mine = self.store.birthday(viewer.name)
        coming = []
        for entry in self.store.birthdays():
            offset = relative_day(entry["month"], entry["day"], today, options.past_days)
            if offset > options.upcoming_days or not self.visible_to(entry, viewer):
                continue
            coming.append({"name": entry["name"], "month": entry["month"], "day": entry["day"], "inDays": offset,
                           "mine": entry["name_key"] == viewer.name.casefold()})
        coming.sort(key=lambda e: (e["inDays"], e["name"].casefold()))
        return {
            "name": viewer.name,
            "mine": {"month": mine["month"], "day": mine["day"], "public": bool(mine["public"])} if mine else None,
            "today": bool(mine) and days_until(mine["month"], mine["day"], today) == 0,
            "coming": coming[:80], "days": options.upcoming_days, "pastDays": options.past_days,
            "greetInGame": options.greet, "announce": options.announce,
            "date": today.isoformat(),
            # players set their birthday once; changing it is up to whoever manages birthdays
            "locked": mine is not None and not viewer.can("birthdays"),
            # module_social: the birthday is set in the profile (个人主页); this widget only lists them
            "inProfile": self.website.extension("social") is not None,
        }

    def _enabled(self) -> None:
        if not self.options.enabled:
            raise self._error(404, "本站没有开启生日功能")

    async def set_birthday(self, request: Any, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        self._enabled()
        if self.store.birthday(viewer.name) is not None and not viewer.can("birthdays"):
            raise self._error(403, "生日只能设置一次，需要修改请联系管理员")
        data = await call.json()
        month, day = self._day(data.get("month"), data.get("day"))
        public = bool(data.get("public", True))
        self.store.set_birthday(viewer.name, month, day, public)
        self.website.audit(viewer, "birthday.set", detail={"month": month, "day": day, "public": public})
        return {"ok": True, "today": self.is_birthday(viewer.name)}

    async def delete_birthday(self, request: Any, call: Any) -> dict[str, Any]:
        viewer = await call.viewer(player=True)
        if not viewer.can("birthdays"):
            raise self._error(403, "生日只能设置一次，需要修改请联系管理员")
        self.store.delete_birthday(viewer.name)
        return {"ok": True}

    # ------------------------------------------------------------ OP / owner

    async def _admin(self, call: Any, gifts: bool = False) -> Any:
        viewer = await call.viewer(player=True)
        self._enabled()
        self.website.require_manage(viewer, "birthdays")
        if gifts and not self._can_edit_gifts(viewer):
            raise self._error(403, "只有已提权的 owner 可以设置生日礼物")
        return viewer

    def _can_edit_gifts(self, viewer: Any) -> bool:
        return viewer.is_owner or (self.options.gift_role == "op" and viewer.can("birthdays"))

    def _admin_widget(self, viewer: Any) -> dict[str, Any]:
        today = self._today()
        entries = [{"name": e["name"], "month": e["month"], "day": e["day"], "public": bool(e["public"]),
                    "inDays": relative_day(e["month"], e["day"], today, self.options.past_days)}
                   for e in self.store.birthdays()]
        entries.sort(key=lambda e: (e["inDays"], e["name"].casefold()))
        return {
            "birthdays": entries,
            "gifts": [self._gift_view(g) for g in self.store.birthday_gifts()],
            "servers": [{"id": s["serverId"], "name": s["displayName"]} for s in self.website.servers()],
            "canEditGifts": self._can_edit_gifts(viewer),
            # gift commands run on servers: OPs only for the servers whose op-list has them
            "giftServers": None if viewer.is_owner else sorted(viewer.ops),
            "example": EXAMPLE, "date": today.isoformat(),
        }

    @staticmethod
    def _gift_view(gift: dict[str, Any]) -> dict[str, Any]:
        return {"id": gift["id"], "name": gift["name"], "servers": gift["servers"], "commands": gift["commands"],
                "enabled": gift["enabled"], "updated": int(gift["updated"] * 1000), "updatedBy": gift["updated_by"],
                "count": len(parse_commands(gift["commands"])) if gift["commands"] else 0}

    async def admin_set_birthday(self, request: Any, call: Any) -> dict[str, Any]:
        """{"name", "month", "day", "public"}: set or change anyone's birthday."""
        viewer = await self._admin(call)
        data = await call.json()
        name = str(data.get("name", "")).strip()
        if not _PLAYER.fullmatch(name):
            raise self._error(400, "玩家名无效")
        month, day = self._day(data.get("month"), data.get("day"))
        previous = self.store.birthday(name)
        public = bool(data.get("public", previous["public"] if previous else True))
        self.store.set_birthday(previous["name"] if previous else name, month, day, public)
        self.website.audit(viewer, "birthday.set", target=name.casefold(),
                           detail={"month": month, "day": day, "public": public})
        return {"ok": True}

    async def admin_delete_birthday(self, request: Any, call: Any) -> dict[str, Any]:
        viewer = await self._admin(call)
        name = request.query.get("name", "").strip()
        if self.store.birthday(name) is None:
            raise self._error(404, "这个玩家没有设置生日")
        self.store.delete_birthday(name)
        self.website.audit(viewer, "birthday.set", target=name.casefold(), detail={"cleared": True})
        return {"ok": True}

    def _clean_gift(self, data: dict[str, Any]) -> tuple[str, list[str], str, bool]:
        name = " ".join(str(data.get("name", "")).split())[:40] or "生日礼物"
        known = {s["serverId"] for s in self.website.servers()}
        servers = data.get("servers") or []
        if not isinstance(servers, list) or not all(isinstance(s, str) for s in servers):
            raise self._error(400, "服务器列表无效")
        servers = [s for s in dict.fromkeys(servers) if s in known or not known][:20]
        commands = str(data.get("commands", ""))
        if len(commands) > 20000:
            raise self._error(400, "命令太长")
        try:
            if not parse_commands(commands):
                raise self._error(400, "至少写一条命令")
        except GiftError as error:
            raise self._error(400, str(error)) from error
        return name, servers, commands, bool(data.get("enabled", True))

    async def save_gift(self, request: Any, call: Any) -> dict[str, Any]:
        """POST /api/admin/birthday-gifts (new) or PUT /api/admin/birthday-gifts/{id}."""
        viewer = await self._admin(call, gifts=True)
        gift_id = int(call.match["id"]) if call.match.groupdict().get("id") else None
        if gift_id is not None and self.store.birthday_gift(gift_id) is None:
            raise self._error(404, "没有这份礼物")
        name, servers, commands, enabled = self._clean_gift(await call.json())
        if not viewer.is_owner and (not servers or any(not viewer.server_op(s) for s in servers)):
            raise self._error(403, "生日礼物会在服务器上执行命令：只能选择你是 OP 的服务器（全部服务器需要已提权的 owner）")
        gift_id = self.store.save_birthday_gift(gift_id, name, servers, commands, enabled, viewer.name)
        self.website.audit(viewer, "birthday.gift", detail={"id": gift_id, "name": name, "servers": servers,
                                                            "enabled": enabled, "commands": len(parse_commands(commands))})
        return {"ok": True, "id": gift_id}

    async def delete_gift(self, request: Any, call: Any) -> dict[str, Any]:
        viewer = await self._admin(call, gifts=True)
        gift = self.store.birthday_gift(int(call.match["id"]))
        if gift is None:
            raise self._error(404, "没有这份礼物")
        if not viewer.is_owner and (not gift["servers"] or any(not viewer.server_op(x) for x in gift["servers"])):
            raise self._error(403, "这份礼物会在你不是 OP 的服务器上执行，只有已提权的 owner 可以删除")
        self.store.delete_birthday_gift(gift["id"])
        self.website.audit(viewer, "birthday.gift", detail={"id": gift["id"], "name": gift["name"], "deleted": True})
        return {"ok": True}

    async def test_gift(self, request: Any, call: Any) -> dict[str, Any]:
        """{"player", "server"}: run the gift now for an online player (to try it out)."""
        viewer = await self._admin(call, gifts=True)
        gift = self.store.birthday_gift(int(call.match["id"]))
        if gift is None:
            raise self._error(404, "没有这份礼物")
        data = await call.json()
        player = str(data.get("player", "")).strip()
        if not _PLAYER.fullmatch(player):
            raise self._error(400, "玩家名无效")
        server = self.website.server_for(str(data.get("server", "")) or None)
        self.website.require_server_op(viewer, server["serverId"])
        commands = fill(parse_commands(gift["commands"]), player, server["displayName"], self._today().isoformat())
        answer = await self.website.request(server["serverId"], "web.birthday",
                                            {"player": player, "title": "", "subtitle": "", "message": "",
                                             "announce": "", "commands": commands})
        if not answer.get("online"):
            raise self._error(409, f"{player} 不在 {server['displayName']} 上，礼物没有发出")
        self.website.audit(viewer, "birthday.gift", target=player.casefold(), server=server["serverId"],
                           detail={"id": gift["id"], "test": True})
        return {"ok": True, "ran": answer.get("commands", len(commands))}

    # ------------------------------------------------------------ in game

    @staticmethod
    def _message(template: str, name: str) -> str:
        return template.replace("{player}", name)

    async def loop(self) -> None:
        """Greets players whose birthday it is when they are online (once a day on each server)."""
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            try:
                await self.greet()
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.exception("生日祝福检查失败")

    async def greet(self) -> int:
        options = self.options
        website = self.website
        if website is None or self.store is None or not options.enabled:
            return 0
        gifts = [g for g in self.store.birthday_gifts() if g["enabled"]]
        if not (options.greet or options.announce or gifts):
            return 0
        today = self._today()
        names = {e["name_key"]: e["name"] for e in self.store.birthdays()
                 if days_until(e["month"], e["day"], today) == 0}
        if not names:
            return 0
        sent = 0
        for server in website.servers():
            players = await website.online_players(server)
            if players is None:
                continue
            online = {name.casefold(): name for name in players}
            for key in names.keys() & online.keys():
                if self.store.greeted(key, server["serverId"], today.isoformat()):
                    continue
                name = online[key]
                payload = {
                    "player": name,
                    "title": self._message(options.title, name) if options.greet else "",
                    "subtitle": self._message(options.subtitle, name) if options.greet else "",
                    "message": self._message(options.message, name) if options.greet else "",
                    "announce": self._message(options.announce_message, name) if options.announce else "",
                    "commands": [command for gift in gifts if not gift["servers"] or server["serverId"] in gift["servers"]
                                 for command in fill(parse_commands(gift["commands"]), name, server["displayName"],
                                                     today.isoformat())],
                }
                try:
                    answer = await website.request(server["serverId"], "web.birthday", payload)
                except website.Error as error:
                    # e.g. a plugin older than 2.0.0-alpha.1: try again tomorrow, not every minute
                    LOGGER.warning("向 %s 发送 %s 的生日祝福失败：%s", server["displayName"], name, error.message)
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    continue
                if answer.get("online"):
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    sent += 1
        return sent
