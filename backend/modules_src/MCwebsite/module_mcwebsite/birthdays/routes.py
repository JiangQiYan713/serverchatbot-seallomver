"""The birthday widget (set / change / clear my birthday, today's and coming
birthdays), the page effect on the day and the greeting in game."""
from __future__ import annotations

import asyncio
import calendar
import logging
from datetime import date
from typing import Any

from aiohttp import web

from ..core.http import ApiError
from ..core.records import Session

LOGGER = logging.getLogger(__name__)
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

    def is_birthday(self, name: str) -> bool:
        if not self.options.birthdays_enabled:
            return False
        entry = self.store.birthday(name)
        return entry is not None and days_until(entry["month"], entry["day"], self._today()) == 0

    async def _widget_birthday(self, session: Session) -> dict[str, Any]:
        today = self._today()
        mine = self.store.birthday(session.name)
        coming = []
        for entry in self.store.birthdays():
            if not entry["public"] and entry["name_key"] != session.name.casefold():
                continue
            left = days_until(entry["month"], entry["day"], today)
            if left <= self.options.birthdays_upcoming_days:
                coming.append({"name": entry["name"], "month": entry["month"], "day": entry["day"], "inDays": left,
                               "mine": entry["name_key"] == session.name.casefold()})
        coming.sort(key=lambda e: (e["inDays"], e["name"].casefold()))
        return {
            "name": session.name,
            "mine": {"month": mine["month"], "day": mine["day"], "public": bool(mine["public"])} if mine else None,
            "today": bool(mine) and days_until(mine["month"], mine["day"], today) == 0,
            "coming": coming[:50], "days": self.options.birthdays_upcoming_days,
            "greetInGame": self.options.birthdays_greet, "announce": self.options.birthdays_announce,
            "date": today.isoformat(),
        }

    async def set_birthday(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        if not self.options.birthdays_enabled:
            raise ApiError(404, "本站没有开启生日功能")
        data = await self._json(request)
        month, day = valid_day(data.get("month"), data.get("day"))
        public = bool(data.get("public", True))
        self.store.set_birthday(session.name, month, day, public)
        self.store.audit(session.name, session.role, "birthday.set", ip=self.client_ip(request),
                         detail={"month": month, "day": day, "public": public})
        return web.json_response({"ok": True, "today": self.is_birthday(session.name)})

    async def delete_birthday(self, request: web.Request) -> web.StreamResponse:
        session = self._require(request, player=True)
        self.store.delete_birthday(session.name)
        return web.json_response({"ok": True})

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
        if not self.options.birthdays_enabled or not (self.options.birthdays_greet or self.options.birthdays_announce):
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
                }
                try:
                    answer = await self._request(server["serverId"], "web.birthday", payload)
                except ApiError as error:
                    # e.g. a plugin older than 1.5.0-beta.3: try again tomorrow, not every minute
                    LOGGER.warning("向 %s 发送 %s 的生日祝福失败：%s", server["displayName"], name, error.message)
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    continue
                if answer.get("online"):
                    self.store.mark_greeted(key, server["serverId"], today.isoformat())
                    sent += 1
        return sent
