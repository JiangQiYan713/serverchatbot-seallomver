"""How a 多服运算排行榜 shows its numbers (2.11.0-beta.2).

A board's result is a plain number. Boards such as ``statistic_time_played`` show durations on the
servers ("1w 2d 3h", "2天 3小时", "1 day, 2 hours"…), so the creator picks one source server's way of
showing its scores and the website shows the results the same way.

``learn`` reads a server's rows (score + the text the server shows for it) and works out a format:

* ``duration``: numbers followed by unit names (weeks … seconds, any language listed in ``UNITS``);
  the unit names, separators, how many parts are shown and how the score relates to seconds (seconds,
  ticks, milliseconds, minutes, hours) come from the rows.
* ``clock``: ``h:mm:ss`` / ``d:hh:mm:ss``.

``render`` shows a number in a learned format; ``clean`` checks a format sent by the browser.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .formula import format_value

# unit name (casefolded) → seconds
UNITS: dict[str, int] = {}
for _seconds, _names in (
    (31_536_000, "y yr yrs year years 年 jahr jahre"),
    (2_592_000, "mo mon month months 月 个月 個月 monat monate"),
    (604_800, "w wk wks week weeks 周 週 星期 礼拜 禮拜 woche wochen"),
    (86_400, "d day days 天 日 tag tage"),
    (3_600, "h hr hrs hour hours 时 時 小时 小時 時間 std stunde stunden"),
    (60, "m min mins minute minutes 分 分钟 分鐘 minuten"),
    (1, "s sec secs second seconds 秒 sek sekunde sekunden"),
):
    for _name in _names.split():
        UNITS[_name] = _seconds
del _seconds, _names, _name

SCALES = (1.0, 20.0, 1000.0, 1 / 60, 1 / 3600)   # score per second: seconds, ticks, ms, minutes, hours
COLOR = re.compile(r"[§&][0-9a-fk-orx]", re.IGNORECASE)
PART = re.compile(r"(\d+(?:\.\d+)?)(\s*)([^\W\d_]+)")
CLOCK = re.compile(r"^(?:(\d+):)?(\d+):(\d{2}):(\d{2})$|^(\d+):(\d{2})$")
MAX_LABEL = 12
MAX_SEPARATOR = 4


def _plain(text: str) -> str:
    return " ".join(COLOR.sub("", str(text)).split())


def _duration(text: str) -> tuple[float, list[tuple[float, str, int]], list[str], bool] | None:
    """seconds, the parts (number, unit name, unit seconds), the text between parts, number–name space."""
    text = _plain(text)
    parts, between, spaced, end = [], [], False, 0
    for match in PART.finditer(text):
        seconds = UNITS.get(match.group(3).casefold())
        if seconds is None:
            return None
        if parts:
            between.append(text[end:match.start()])
        elif match.start():
            return None
        spaced |= bool(match.group(2))
        parts.append((float(match.group(1)), match.group(3), seconds))
        end = match.end()
    if not parts or text[end:].strip(" ,.;"):
        return None
    if len({p[2] for p in parts}) != len(parts) or [p[2] for p in parts] != sorted((p[2] for p in parts), reverse=True):
        return None
    return sum(n * s for n, _, s in parts), parts, between, spaced


def _clock(text: str) -> float | None:
    match = CLOCK.match(_plain(text))
    if not match:
        return None
    if match.group(5) is not None:
        return int(match.group(5)) * 60 + int(match.group(6))
    days = int(match.group(1) or 0)
    return days * 86_400 + int(match.group(2)) * 3_600 + int(match.group(3)) * 60 + int(match.group(4))


def _scale(pairs: list[tuple[float, float]]) -> float | None:
    """Score per second, from (score, seconds shown) pairs; the text may leave out the smallest units."""
    ratios = sorted(score / seconds for score, seconds in pairs if seconds > 0 and score > 0)
    if not ratios:
        return None
    middle = ratios[len(ratios) // 2]
    best = min(SCALES, key=lambda scale: abs(math.log(middle / scale)))
    return best if abs(math.log(middle / best)) < math.log(1.5) else None


def learn(rows: list[tuple[float, str]]) -> dict[str, Any] | None:
    """A format from (score, shown text) rows, or None when the text is not a duration."""
    rows = [(float(score), str(text)) for score, text in rows if text and isinstance(score, (int, float))]
    if not rows:
        return None
    clocks = [(score, _clock(text)) for score, text in rows]
    if all(seconds is not None for _, seconds in clocks):
        scale = _scale(clocks)  # type: ignore[arg-type]
        days = any(_plain(text).count(":") == 3 for _, text in rows)
        return {"kind": "clock", "scale": scale, "days": days} if scale else None
    parsed = [(score, _duration(text)) for score, text in rows]
    if any(found is None for _, found in parsed):
        return None
    scale = _scale([(score, found[0]) for score, found in parsed])  # type: ignore[index]
    if scale is None:
        return None
    labels: dict[int, dict[str, str]] = {}
    separator, spaced, most = None, False, 1
    for _, (_, parts, between, has_space) in parsed:  # type: ignore[misc]
        spaced |= has_space
        most = max(most, len(parts))
        if between and separator is None:
            separator = between[0]
        for number, name, seconds in parts:
            labels.setdefault(seconds, {})
            labels[seconds].setdefault("one" if number == 1 else "other", name)
    units = []
    for seconds in sorted(labels, reverse=True):
        names = labels[seconds]
        one, other = names.get("one"), names.get("other")
        if other is None and UNITS.get((one + "s").casefold()) == seconds:
            other = one + "s"                                   # only "1 hour" seen: "2 hours"
        if one is None and other.endswith("s") and UNITS.get(other[:-1].casefold()) == seconds:
            one = other[:-1]                                    # only "2 hours" seen: "1 hour"
        units.append([seconds, one or other, other or one])
    return {"kind": "duration", "scale": scale, "units": units, "sep": separator if separator is not None else " ",
            "space": spaced, "parts": most}


def clean(value: Any) -> dict[str, Any] | None:
    """A format sent by the browser, checked (None: plain number); ValueError when it is not valid."""
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise ValueError("显示格式无效")
    scale = value.get("scale")
    if not any(isinstance(scale, (int, float)) and math.isclose(scale, s) for s in SCALES):
        raise ValueError("显示格式无效")
    scale = next(s for s in SCALES if math.isclose(scale, s))
    if value.get("kind") == "clock":
        return {"kind": "clock", "scale": scale, "days": bool(value.get("days"))}
    if value.get("kind") != "duration":
        raise ValueError("显示格式无效")
    units = value.get("units")
    if not isinstance(units, list) or not 1 <= len(units) <= 7:
        raise ValueError("显示格式无效")
    checked = []
    for unit in units:
        if (not isinstance(unit, list) or len(unit) != 3 or unit[0] not in set(UNITS.values())
                or not all(isinstance(n, str) and 0 < len(n) <= MAX_LABEL for n in unit[1:])):
            raise ValueError("显示格式无效")
        checked.append([int(unit[0]), unit[1], unit[2]])
    if [u[0] for u in checked] != sorted({u[0] for u in checked}, reverse=True):
        raise ValueError("显示格式无效")
    sep, parts = value.get("sep", " "), value.get("parts", len(checked))
    if not isinstance(sep, str) or len(sep) > MAX_SEPARATOR or isinstance(parts, bool) or not isinstance(parts, int):
        raise ValueError("显示格式无效")
    return {"kind": "duration", "scale": scale, "units": checked, "sep": sep, "space": bool(value.get("space")),
            "parts": max(1, min(len(checked), parts))}


def render(value: float, display: dict[str, Any] | None, decimals: int) -> str:
    """The text shown for one result."""
    if not display or not math.isfinite(value):
        return format_value(value, decimals)
    sign = "-" if value < 0 else ""
    seconds = int(abs(value) / display["scale"])
    if display["kind"] == "clock":
        hours, rest = divmod(seconds, 3_600)
        if display.get("days"):
            days, hours = divmod(hours, 24)
            return f"{sign}{days}:{hours:02d}:{rest // 60:02d}:{rest % 60:02d}"
        return f"{sign}{hours}:{rest // 60:02d}:{rest % 60:02d}"
    units = display["units"]
    space = " " if display.get("space") else ""
    shown = []
    for index, (size, one, other) in enumerate(units):
        count, seconds = divmod(seconds, size) if index < len(units) - 1 else (seconds // size, 0)
        if count or (not shown and index == len(units) - 1):
            shown.append(f"{count}{space}{one if count == 1 else other}")
        if len(shown) >= display["parts"]:
            break
    return sign + display["sep"].join(shown)
