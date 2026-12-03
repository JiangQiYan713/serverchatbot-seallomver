"""Daily quiet windows for connection-loss alerts (e.g. a nightly router reboot)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_WINDOW = re.compile(r"\s*([01]?\d|2[0-3]):([0-5]\d)\s*-\s*([01]?\d|2[0-3]):([0-5]\d)\s*")


def resolve_timezone(name: str) -> tzinfo:
    """"local" means this machine's timezone; anything else is an IANA name."""
    if not name or name.casefold() == "local":
        local = datetime.now().astimezone().tzinfo
        assert local is not None
        return local
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError(
            f"health.timezone 无效: {name!r}（Windows 需要安装 tzdata 包）"
        ) from error


@dataclass(frozen=True, slots=True)
class QuietWindow:
    start: time
    end: time

    def contains(self, moment: time) -> bool:
        if self.start <= self.end:
            return self.start <= moment < self.end
        # Crosses midnight, e.g. 23:50-00:20.
        return moment >= self.start or moment < self.end


@dataclass(frozen=True, slots=True)
class QuietWindows:
    windows: tuple[QuietWindow, ...]

    @classmethod
    def parse(cls, values: tuple[str, ...] | list[str]) -> "QuietWindows":
        parsed = []
        for value in values:
            match = _WINDOW.fullmatch(str(value))
            if match is None:
                raise ValueError(
                    f"health.quiet_windows 项 {value!r} 格式应为 HH:MM-HH:MM"
                )
            start = time(int(match.group(1)), int(match.group(2)))
            end = time(int(match.group(3)), int(match.group(4)))
            if start == end:
                raise ValueError(f"health.quiet_windows 项 {value!r} 起止时间不能相同")
            parsed.append(QuietWindow(start, end))
        return cls(tuple(parsed))

    def seconds_remaining(self, now: datetime) -> float:
        """Seconds until no window covers ``now``; 0 when outside all windows."""
        if not self.windows:
            return 0.0
        cursor = now
        # Overlapping/adjacent windows are walked minute by minute; bounded to a day.
        for _ in range(24 * 60 + 1):
            active = [w for w in self.windows if w.contains(cursor.time().replace(tzinfo=None))]
            if not active:
                return max(0.0, (cursor - now).total_seconds())
            ends = []
            for window in active:
                end = cursor.replace(
                    hour=window.end.hour, minute=window.end.minute,
                    second=0, microsecond=0,
                )
                if end <= cursor:
                    end += timedelta(days=1)
                ends.append(end)
            cursor = min(ends)
        return 24 * 3600.0
