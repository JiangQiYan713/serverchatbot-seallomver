"""BirthdayModule: options, birthday.db (moved from website.db once) and the greeting loop."""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Any

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .store import LEGACY_TABLES, BirthdayStore


@dataclass(frozen=True, slots=True)
class BirthdayOptions:
    enabled: bool = True
    upcoming_days: int = 30
    past_days: int = 5
    greet: bool = True
    announce: bool = True
    gift_role: str = "op"
    title: str = "&6生日快乐！"
    subtitle: str = "&e{player}，祝你生日快乐"
    message: str = "&d✿ {player}，今天是你的生日，祝你生日快乐！"
    announce_message: str = "&e✦ 今天是 &6{player} &e的生日，大家一起祝 TA 生日快乐吧！"

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> BirthdayOptions:
        def flag(key: str, default: bool) -> bool:
            value = raw.get(key, default)
            if not isinstance(value, bool):
                raise ValueError(f"{key} 必须是 true 或 false")
            return value

        def number(key: str, default: int, high: int) -> int:
            value = raw.get(key, default)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{key} 必须是不小于 0 的整数")
            return min(value, high)

        return cls(
            flag("enabled", True), number("upcoming_days", 30, 366), number("past_days", 5, 60),
            flag("greet_in_game", True), flag("announce", True),
            "owner" if str(raw.get("gift_role", "op")).strip().lower() == "owner" else "op",
            str(raw.get("title", cls.title))[:100], str(raw.get("subtitle", cls.subtitle))[:100],
            str(raw.get("message", cls.message))[:300], str(raw.get("announce_message", cls.announce_message))[:300],
        )


class BirthdayModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: BirthdayOptions | None):
        super().__init__(context)
        self._options = options
        self.store: BirthdayStore | None = None
        self.web: Any = None
        self._tasks: list[asyncio.Task[None]] = []
        self._task: asyncio.Task[None] | None = None

    @property
    def options(self) -> BirthdayOptions:
        if self._options is not None:
            return self._options
        website = self.website()     # no config_birthday.yml: config_MCwebsite.yml's birthdays section
        if website is None:
            return BirthdayOptions()
        legacy = website.legacy_option
        defaults = BirthdayOptions()
        return BirthdayOptions(**{field: legacy("birthdays_" + field,
                                                getattr(defaults, field))
                                  for field in BirthdayOptions.__dataclass_fields__})

    def website(self) -> Any | None:
        return self.context.service("website")

    async def start(self) -> None:
        website = self.website()
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "online_players"):
            raise ModuleError("需要 module_MCwebsite 2.12.0-beta.1+：请先更新它（module update MCwebsite）")
        if self._options is not None:   # config_birthday.yml as the shell made it from the example: keep the old settings
            adopted = website.adopt_section(self.context, "birthdays", self._options == BirthdayOptions())
            if adopted is not None:
                try:
                    self._options = BirthdayOptions.from_config(adopted)
                except (ValueError, TypeError) as error:
                    raise ModuleError(f"config_birthday.yml：{error}") from error
                self.context.logger.info("已把 config_MCwebsite.yml 里 birthdays 的设置写进 config_birthday.yml")
        self.store = BirthdayStore(self.context.data_dir / "birthday.db")
        if not self.store.migrated():
            counts = self.store.copy_legacy({table: website.legacy_rows(table) for table in LEGACY_TABLES})
            if any(counts.values()):
                self.context.logger.info("已从 module_MCwebsite 搬来 %d 个生日、%d 份生日礼物",
                                         counts["birthdays"], counts["birthday_gifts"])
        from .web import BirthdayWeb
        self.web = BirthdayWeb(self)
        if not website.registered(self.web):
            website.register(self.web)
        self._task = asyncio.create_task(self.web.loop(), name="birthday-greetings")
        self._tasks = [asyncio.create_task(self._keep_registered(), name="birthday-register")]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        website = self.website()
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if self.store is not None:
            self.store.close()
            self.store = None

    async def _keep_registered(self) -> None:
        """Registers the extension again after module_MCwebsite was reloaded (it then has a new website service)."""
        while True:
            await asyncio.sleep(5)
            website = self.website()
            if website is not None and self.web is not None and not website.registered(self.web):
                website.register(self.web)


def setup(context: ModuleContext) -> BirthdayModule:
    raw = context.config
    if not raw:
        return BirthdayModule(context, None)
    try:
        return BirthdayModule(context, BirthdayOptions.from_config(raw))
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_birthday.yml：{error}") from error
