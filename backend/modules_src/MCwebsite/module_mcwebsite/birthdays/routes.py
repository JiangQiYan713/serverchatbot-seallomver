"""The birthday widget (set / change / clear my birthday, today's and coming
birthdays), the page effect on the day and the greeting in game."""
from __future__ import annotations

import asyncio
import calendar
import logging
import re
from datetime import date
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session
from .gifts import EXAMPLE, GiftError, fill, parse_commands

LOGGER = logging.getLogger(__name__)
_PLAYER = re.compile(r"[A-Za-z0-9_.\-]{2,32}")
CHECK_SECONDS = 60


def celebrated_on(month: int, day: int, year: int) -> date:
    """The day a birthday is celebrated in ``year`` (29 February → 28 February
    when the year has none)."""
    if month == 2 and day == 29 and not calendar.isleap(year):
        return date(year, 2, 28)
    return date(year, month, day)


def days_until(month: int, day: int, today: date) -> int:
    next_day = celebrated_on(month, day, today.year)
    if next_day < today:
        next_day = celebrated_on(month, day, today.year + 1)
    return (next_day - today).days


def days_since(month: int, day: int, today: date) -> int:
    """How many days ago the last birthday was (0 = today)."""
    last = celebrated_on(month, day, today.year)
    if last > today:
        last = celebrated_on(month, day, today.year - 1)
    return (today - last).days


def relative_day(month: int, day: int, today: date, past_days: int) -> int:
    """Days to the birthday (0 = today), or minus the days since it when that was at most
    ``past_days`` ago, so lists show "3 天前" instead of "362 天后"."""
    ago = days_since(month, day, today)
    return -ago if 0 < ago <= past_days else days_until(month, day, today)


def valid_day(month: Any, day: Any) -> tuple[int, int]:
    if not isinstance(month, int) or not isinstance(day, int) or isinstance(month, bool) or isinstance(day, bool):
        raise ApiError(400, "请选择月份和日期")
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(2024, month)[1]:  # 2024: 29 February is valid
        raise ApiError(400, "日期无效")
    return month, day


class BirthdayRoutes:
    """/api/widget/birthday, PUT / DELETE /api/birthday and the greeting loop."""

    def _today(self) -> date:
        return date.today()

    def birthday_text(self, name: str, raw: bool = False) -> str:
        """"M月D日" for a public birthday (profiles of module_social), else ""; ``raw``: also a private one."""
        entry = self.store.birthday(name) if self.options.birthdays_enabled else None
        if entry is None or (not entry["public"] and not raw):
            return ""
        return f"{entry['month']}月{entry['day']}日"

    def is_birthday(self, name: str) -> bool:
        if not self.options.birthdays_enabled:
            return False
        entry = self.store.birthday(name)
        return entry is not None and days_until(entry["month"], entry["day"], self._today()) == 0

    def birthday_visible_to(self, entry: dict[str, Any], session: Session) -> bool:
        """With module_social: its 隐私设置 → 谁可以看到我的生日; otherwise the public switch."""
        if entry["name_key"] == session.name.casefold() or session.owner:
            return True
        social = self.website_api.extension("social")
        check = getattr(social, "birthday_visible", None)
        if callable(check):
            try:
                return bool(check(entry["name"], "" if session.guest else session.name, bool(entry["public"])))
            except Exception:   # noqa: BLE001 - the social module stopped: fall back to the switch
                pass
        return bool(entry["public"])

    async def _widget_birthday(self, session: Session) -> dict[str, Any]:
        today = self._today()
        mine = self.store.birthday(session.name)
        coming = []
        for entry in self.store.birthdays():
            offset = relative_day(entry["month"], entry["day"], today, self.options.birthdays_past_days)
            if offset > self.options.birthdays_upcoming_days:
                continue
            if not self.birthday_visible_to(entry, session):
                continue
            coming.append({"name": entry["name"], "month": entry["month"], "day": entry["day"], "inDays": offset,
                           "mine": entry["name_key"] == session.name.casefold()})
        coming.sort(key=lambda e: (e["inDays"], e["name"].casefold()))
        return {
            "name": session.name,
            "mine": {"month": mine["month"], "day": mine["day"], "public": bool(mine["public"])} if mine else None,
            "today": bool(mine) and days_until(mine["month"], mine["day"], today) == 0,
            "coming": coming[:80], "days": self.options.birthdays_upcoming_days, "pastDays": self.options.birthdays_past_days,
            "greetInGame": self.options.birthdays_greet, "announce": self.options.birthdays_announce,
            "date": today.isoformat(),
            # players set their birthday once; changing it is up to whoever manages birthdays
            "locked": mine is not None and not self.can_manage(session, "birthdays"),
            # module_social: the birthday is set in the profile (个人主页); this widget only lists them
            "inProfile": self.website_api.extension("social") is not None,
        }

    async def set_birthday(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        if not self.options.birthdays_enabled:
            raise ApiError(404, "本站没有开启生日功能")
        if self.store.birthday(session.name) is not None and not self.can_manage(session, "birthdays"):
            raise ApiError(403, "生日只能设置一次，需要修改请联系管理员")
        data = await self._json(request)
        month, day = valid_day(data.get("month"), data.get("day"))
        public = bool(data.get("public", True))
        self.store.set_birthday(session.name, month, day, public)
        self.store.audit(session.name, session.role, "birthday.set", ip=self.client_ip(request),
                         detail={"month": month, "day": day, "public": public})
        return web.json_response({"ok": True, "today": self.is_birthday(session.name)})

    async def delete_birthday(self, request: web.Request) -> web.StreamResponse:
        session = await self._refresh_role(self._require(request, player=True))
        if not self.can_manage(session, "birthdays"):
            raise ApiError(403, "生日只能设置一次，需要修改请联系管理员")
        self.store.delete_birthday(session.name)
        return web.json_response({"ok": True})

    # ------------------------------------------------------------ OP / owner

    async def _birthday_admin(self, request: web.Request, gifts: bool = False) -> Session:
        session = await self._refresh_role(self._require(request, player=True))
        if not self.options.birthdays_enabled:
            raise ApiError(404, "本站没有开启生日功能")
        self.require_manage(session, "birthdays")
        if gifts and not self._can_edit_gifts(session):
            raise ApiError(403, "只有已提权的 owner 可以设置生日礼物")
        return session

    def _can_edit_gifts(self, session: Session) -> bool:
        return session.owner or (self.options.birthdays_gift_role == "op" and self.can_manage(session, "birthdays"))

    async def _widget_birthdays(self, session: Session) -> dict[str, Any]:
        today = self._today()
        entries = [{"name": e["name"], "month": e["month"], "day": e["day"], "public": bool(e["public"]),
                    "inDays": relative_day(e["month"], e["day"], today, self.options.birthdays_past_days)}
                   for e in self.store.birthdays()]
        entries.sort(key=lambda e: (e["inDays"], e["name"].casefold()))
        return {
            "birthdays": entries,
            "gifts": [self._gift_view(g) for g in self.store.birthday_gifts()],
            "servers": [{"id": s["serverId"], "name": s["displayName"]} for s in self.data_servers()],
            "canEditGifts": self._can_edit_gifts(session),
            # gift commands run on servers: OPs only for the servers whose op-list has them
            "giftServers": None if session.owner else sorted(session.ops),
            "example": EXAMPLE, "date": today.isoformat(),
        }

    @staticmethod
    def _gift_view(gift: dict[str, Any]) -> dict[str, Any]:
        return {"id": gift["id"], "name": gift["name"], "servers": gift["servers"], "commands": gift["commands"],
                "enabled": gift["enabled"], "updated": int(gift["updated"] * 1000), "updatedBy": gift["updated_by"],
                "count": len(parse_commands(gift["commands"])) if gift["commands"] else 0}

    async def admin_set_birthday(self, request: web.Request) -> web.StreamResponse:
        """{"name", "month", "day", "public"}: set or change anyone's birthday."""
        session = await self._birthday_admin(request)
        data = await self._json(request)
        name = str(data.get("name", "")).strip()
        if not _PLAYER.fullmatch(name):
            raise ApiError(400, "玩家名无效")
        month, day = valid_day(data.get("month"), data.get("day"))
        previous = self.store.birthday(name)
        public = bool(data.get("public", previous["public"] if previous else True))
        self.store.set_birthday(previous["name"] if previous else name, month, day, public)
        self.store.audit(session.name, session.role, "birthday.set", target=name.casefold(), ip=self.client_ip(request),
                         detail={"month": month, "day": day, "public": public})
        return web.json_response({"ok": True})

    async def admin_delete_birthday(self, request: web.Request) -> web.StreamResponse:
        session = await self._birthday_admin(request)
        name = request.query.get("name", "").strip()
        if self.store.birthday(name) is None:
            raise ApiError(404, "这个玩家没有设置生日")
        self.store.delete_birthday(name)
        self.store.audit(session.name, session.role, "birthday.set", target=name.casefold(), ip=self.client_ip(request),
                         detail={"cleared": True})
        return web.json_response({"ok": True})

    def _clean_gift(self, data: dict[str, Any]) -> tuple[str, list[str], str, bool]:
        name = " ".join(str(data.get("name", "")).split())[:40] or "生日礼物"
        known = {s["serverId"] for s in self.data_servers()}
        servers = data.get("servers") or []
        if not isinstance(servers, list) or not all(isinstance(s, str) for s in servers):
            raise ApiError(400, "服务器列表无效")
        servers = [s for s in dict.fromkeys(servers) if s in known or not known][:20]
        commands = str(data.get("commands", ""))
        if len(commands) > 20000:
            raise ApiError(400, "命令太长")
        try:
            if not parse_commands(commands):
                raise ApiError(400, "至少写一条命令")
        except GiftError as error:
            raise ApiError(400, str(error)) from error
        return name, servers, commands, bool(data.get("enabled", True))

    async def save_birthday_gift(self, request: web.Request) -> web.StreamResponse:
        """POST /api/admin/birthday-gifts (new) or PUT /api/admin/birthday-gifts/{id}."""
        session = await self._birthday_admin(request, gifts=True)
        gift_id = int(request.match_info["id"]) if "id" in request.match_info else None
        if gift_id is not None and self.store.birthday_gift(gift_id) is None:
            raise ApiError(404, "没有这份礼物")
        name, servers, commands, enabled = self._clean_gift(await self._json(request))
        if not session.owner and (not servers or any(not session.server_op(s) for s in servers)):
            raise ApiError(403, "生日礼物会在服务器上执行命令：只能选择你是 OP 的服务器（全部服务器需要已提权的 owner）")
        gift_id = self.store.save_birthday_gift(gift_id, name, servers, commands, enabled, session.name)
        self.store.audit(session.name, session.role, "birthday.gift", ip=self.client_ip(request),
                         detail={"id": gift_id, "name": name, "servers": servers, "enabled": enabled,
                                 "commands": len(parse_commands(commands))})
        return web.json_response({"ok": True, "id": gift_id})

    async def delete_birthday_gift(self, request: web.Request) -> web.StreamResponse:
        session = await self._birthday_admin(request, gifts=True)
        gift = self.store.birthday_gift(int(request.match_info["id"]))
        if gift is None:
            raise ApiError(404, "没有这份礼物")
        if not session.owner and (not gift["servers"] or any(not session.server_op(x) for x in gift["servers"])):
            raise ApiError(403, "这份礼物会在你不是 OP 的服务器上执行，只有已提权的 owner 可以删除")
        self.store.delete_birthday_gift(gift["id"])
        self.store.audit(session.name, session.role, "birthday.gift", ip=self.client_ip(request),
                         detail={"id": gift["id"], "name": gift["name"], "deleted": True})
        return web.json_response({"ok": True})

    async def test_birthday_gift(self, request: web.Request) -> web.StreamResponse:
        """{"player", "server"}: run the gift now for an online player (to try it out)."""
        session = await self._birthday_admin(request, gifts=True)
        gift = self.store.birthday_gift(int(request.match_info["id"]))
        if gift is None:
            raise ApiError(404, "没有这份礼物")
        data = await self._json(request)
        player = str(data.get("player", "")).strip()
        if not _PLAYER.fullmatch(player):
            raise ApiError(400, "玩家名无效")
        server = self.server_for(str(data.get("server", "")) or None)
        self.require_server_op(session, server["serverId"])
        commands = fill(parse_commands(gift["commands"]), player, server["displayName"], self._today().isoformat())
        answer = await self._request(server["serverId"], "web.birthday",
                                     {"player": player, "title": "", "subtitle": "", "message": "", "announce": "",
                                      "commands": commands})
        if not answer.get("online"):
            raise ApiError(409, f"{player} 不在 {server['displayName']} 上，礼物没有发出")
        self.store.audit(session.name, session.role, "birthday.gift", target=player.casefold(), server=server["serverId"],
                         ip=self.client_ip(request), detail={"id": gift["id"], "test": True})
        return web.json_response({"ok": True, "ran": answer.get("commands", len(commands))})

    # ------------------------------------------------------------ in game

    def _message(self, template: str, name: str) -> str:
        return template.replace("{player}", name)

    async def birthday_loop(self) -> None:
        """Greets players whose birthday it is when they are online (once a day on each server)."""
        while True:
            await asyncio.sleep(CHECK_SECONDS)
            try:
                await self.greet_birthdays()
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.exception("生日祝福检查失败")

    async def greet_birthdays(self) -> int:
        gifts = [g for g in self.store.birthday_gifts() if g["enabled"]] if self.options.birthdays_enabled else []
        if not self.options.birthdays_enabled or not (self.options.birthdays_greet or self.options.birthdays_announce or gifts):
            return 0
        today = self._today()
        names = {e["name_key"]: e["name"] for e in self.store.birthdays()
                 if days_until(e["month"], e["day"], today) == 0}
        if not names:
            return 0
        sent = 0
        for server in self.data_servers():
            try:
                result = await self._overview_data(server)
            except ApiError:
                continue
            online = {str(p.get("name", "")).casefold(): str(p.get("name", ""))
                      for p in ((result[1] if result else {}) or {}).get("players") or []}
            for key in names.keys() & online.keys():
                if self.store.greeted(key, server["serverId"], today.isoformat()):
                    continue
                name = online[key]
                options = self.options
                payload = {
                    "player": name,
                    "title": self._message(options.birthdays_title, name) if options.birthdays_greet else "",
                    "subtitle": self._message(options.birthdays_subtitle, name) if options.birthdays_greet else "",
                    "message": self._message(options.birthdays_message, name) if options.birthdays_greet else "",
                    "announce": self._message(options.birthdays_announce_message, name) if options.birthdays_announce else "",
                    "commands": [command for gift in gifts if not gift["servers"] or server["serverId"] in gift["servers"]
                                 for command in fill(parse_commands(gift["commands"]), name, server["displayName"],
                                                     today.isoformat())],
                }
                try:
                    answer = await self._request(server["serverId"], "web.birthday", payload)
                except ApiError as error:
                    # e.g. a plugin older than 2.0.0-alpha.1: try again tomorrow, not every minute
                    LOGGER.warning("向 %s 发送 %s 的生日祝福失败：%s", server["displayName"], name, error.message)
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    continue
                if answer.get("online"):
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    sent += 1
        return sent
