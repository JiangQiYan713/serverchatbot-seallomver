"""Task periods (how often a task can be done again) and the built-in example tasks."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, tzinfo

PERIOD = re.compile(r"once|daily|weekly|monthly|hours:([1-9]\d{0,2})")
PERIOD_NAMES = {"once": "一次性", "daily": "每天", "weekly": "每周", "monthly": "每月"}


def period_name(period: str) -> str:
    if period.startswith("hours:"):
        return f"每 {period[6:]} 小时"
    return PERIOD_NAMES.get(period, period)


# ------------------------------------------------------------ limited-time tasks (festivals)
#
# The dates a task is open, comma or newline separated:
#   2026-12-25                one day
#   2026-12-24~2026-12-26     from … to … (both days included)
#   12-25  /  12-24~12-26     every year (a range may cross the new year: 12-31~01-02)
# Outside these dates the task is not checked and players do not see it.
_DAY = re.compile(r"(?:(\d{4})-)?(\d{1,2})-(\d{1,2})")
MAX_DATE_ITEMS = 50


class DatesError(ValueError):
    pass


def _day(text: str) -> tuple[int | None, int, int]:
    match = _DAY.fullmatch(text.strip())
    if not match:
        raise DatesError(f"日期格式无效：{text.strip()}（写成 2026-12-25 或每年的 12-25）")
    year = int(match.group(1)) if match.group(1) else None
    month, day = int(match.group(2)), int(match.group(3))
    try:
        date(year or 2024, month, day)          # 2024: a leap year, so 02-29 is allowed every year
    except ValueError as error:
        raise DatesError(f"没有这一天：{text.strip()}") from error
    return year, month, day


def parse_dates(text: str) -> list[tuple[tuple[int | None, int, int], tuple[int | None, int, int]]]:
    """[(start, end)] of (year or None, month, day); raises DatesError."""
    items = [part.strip() for part in re.split(r"[,，\n;；]+", str(text or "")) if part.strip()]
    if len(items) > MAX_DATE_ITEMS:
        raise DatesError(f"最多 {MAX_DATE_ITEMS} 个日期或日期段")
    result = []
    for item in items:
        if item.startswith("#"):
            continue
        start_text, _, end_text = item.replace("～", "~").replace("至", "~").partition("~")
        start = _day(start_text)
        end = _day(end_text) if end_text.strip() else start
        if (start[0] is None) != (end[0] is None):
            raise DatesError(f"{item}：起止日期要么都写年份，要么都不写")
        if start[0] is not None and date(*start) > date(*end):    # type: ignore[arg-type]
            raise DatesError(f"{item}：结束日期早于开始日期")
        result.append((start, end))
    return result


def _resolve(start: tuple[int | None, int, int], end: tuple[int | None, int, int],
             today: date) -> tuple[date, date] | None:
    """The concrete window of one item that contains ``today``, or None."""
    if start[0] is not None:
        first, last = date(*start), date(*end)            # type: ignore[arg-type]
        return (first, last) if first <= today <= last else None

    def on(year: int, month: int, day: int) -> date:
        return date(year, month, min(day, 28)) if (month, day) == (2, 29) and year % 4 else date(year, month, day)

    for year in (today.year - 1, today.year):
        first = on(year, start[1], start[2])
        last = on(year if (end[1], end[2]) >= (start[1], start[2]) else year + 1, end[1], end[2])
        if first <= today <= last:
            return first, last
    return None


def active_window(text: str, today: date) -> tuple[date, date] | None:
    """The window of a limited-time task open on ``today`` (None: closed, or no dates)."""
    try:
        items = parse_dates(text)
    except DatesError:
        return None
    for start, end in items:
        window = _resolve(start, end, today)
        if window is not None:
            return window
    return None


def next_window(text: str, today: date, days: int = 30) -> tuple[date, date] | None:
    """The next window starting within ``days`` days (for "x 天后开始")."""
    for offset in range(1, days + 1):
        future = today + timedelta(days=offset)
        window = active_window(text, future)
        if window is not None and window[0] == future:
            return window
    return None


def period_key(period: str, now: datetime, window: tuple[date, date] | None = None) -> str:
    """Which round of the task ``now`` falls in; one completion per round. A
    limited-time task done "once" can be done again in its next window (next year)."""
    if period == "once":
        return f"once@{window[0].isoformat()}" if window else "once"
    if period == "daily":
        return now.strftime("%Y-%m-%d")
    if period == "weekly":
        year, week, _ = now.isocalendar()
        return f"{year}-W{week:02d}"
    if period == "monthly":
        return now.strftime("%Y-%m")
    hours = int(period[6:])
    return f"h{int(now.timestamp() // 3600) // hours}"


def period_start(period: str, now: datetime, window: tuple[date, date] | None = None) -> datetime:
    """When the current round began (once: the epoch, or the start of a limited-time window)."""
    tz: tzinfo | None = now.tzinfo
    if period == "once":
        if window:
            return datetime(window[0].year, window[0].month, window[0].day, tzinfo=tz)
        return datetime.fromtimestamp(0, tz)
    if period == "daily":
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "weekly":
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return day - timedelta(days=day.weekday())
    if period == "monthly":
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    hours = int(period[6:])
    return datetime.fromtimestamp((int(now.timestamp() // 3600) // hours) * hours * 3600, tz)


# ------------------------------------------------------------ reward commands
#
# Run by the console of a chosen server when the task is completed:
#   · one command per line, the leading / is optional; # starts a comment
#   · {player} the player, {task} the task's name, {server} the server's ID, {date} today
#   · PlaceholderAPI placeholders (%player_level%, %vault_eco_balance% …) are filled in by
#     the plugin for that player just before the command runs
#   · wait <seconds>: delays the commands after it (at most 600 seconds in total)
MAX_COMMANDS = 50
MAX_COMMAND_LINE = 1000
MAX_WAIT = 600.0
_WAIT = re.compile(r"wait\s+(\d+(?:\.\d+)?)\s*s?", re.IGNORECASE)

EXAMPLE_COMMANDS = """# 完成任务后由控制台执行的命令（可以不写）。每行一条，开头的 / 可写可不写，# 开头的是注释。
# {player} 玩家名  {task} 任务名  {server} 服务器 ID  {date} 今天的日期
# 也可以用 PlaceholderAPI 变量（如 %player_level%），执行前由插件按这位玩家替换。
# wait 秒数：等几秒再执行后面的命令（合计最多 600 秒）。
# 例：给计分板 points 加 1 分（计分板要先用 /scoreboard objectives add points dummy 建好）
scoreboard players add {player} points 1
# tellraw {player} {"text":"任务「{task}」完成！你现在是 %player_level% 级","color":"gold"}
"""


class CommandsError(ValueError):
    pass


def parse_commands(text: str) -> list[dict[str, object]]:
    """[{"delay": seconds, "command": text}]; raises CommandsError naming the line."""
    commands: list[dict[str, object]] = []
    delay = 0.0
    for number, raw in enumerate(str(text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        wait = _WAIT.fullmatch(line)
        if wait:
            delay += float(wait.group(1))
            if delay > MAX_WAIT:
                raise CommandsError(f"命令第 {number} 行：wait 合计不能超过 {int(MAX_WAIT)} 秒")
            continue
        if line.lower().startswith("wait"):
            raise CommandsError(f"命令第 {number} 行：wait 后面要写秒数，例如 wait 2")
        line = line.lstrip("/").strip()
        if not line:
            raise CommandsError(f"命令第 {number} 行：只有 /，没有命令")
        if len(line) > MAX_COMMAND_LINE:
            raise CommandsError(f"命令第 {number} 行：太长（最多 {MAX_COMMAND_LINE} 个字符）")
        if any(ord(ch) < 32 for ch in line):
            raise CommandsError(f"命令第 {number} 行：含有控制字符")
        commands.append({"delay": round(delay, 2), "command": line})
        if len(commands) > MAX_COMMANDS:
            raise CommandsError(f"最多 {MAX_COMMANDS} 条命令")
    return commands


def fill_commands(commands: list[dict[str, object]], values: dict[str, str]) -> list[dict[str, object]]:
    result = []
    for item in commands:
        text = str(item["command"])
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        result.append({"delay": item["delay"], "command": text})
    return result


# (tag path, name, description, period, reward, reward hidden, conditions); all start disabled
EXAMPLES = [
    (("每日",), "每日在线 30 分钟", "今天在服务器里玩满 30 分钟。", "daily", 10, False,
     "# ajLeaderboards 里要有 statistic_time_played 排行榜（/ajlb add statistic_time_played）。\n"
     "# 它的值是 tick：1 秒 = 20 tick，30 分钟 = 36000\n"
     "ajlb statistic_time_played daily >= 36000\n"),
    (("成长",), "等级达到 15 级", "经验等级达到 15 级（一次性）。", "once", 50, False,
     "# 进度条：起始值 0，目标 15，当前等级 2 时显示 2/15\n"
     "papi %player_level% >= 15\n"
     "start 0\n"),
    (("每周",), "本周挖 500 块石头", "这一周里挖掉 500 块石头。", "weekly", 20, False,
     "# 需要 PlaceholderAPI 的 Statistic 扩展（/papi ecloud download Statistic）\n"
     "# start period：从本周第一次检测到的数量开始算，只统计本周新挖的\n"
     "papi %statistic_mine_block:STONE% >= 500\n"
     "start period\n"),
    (("跑酷",), "完成一次跑酷", "今天完成任意一个跑酷。", "daily", 5, False,
     "# 需要 Parkour 插件（A5H73Y）；完成跑酷时插件会记下来\n"
     "parkour finish any 1\n"),
    (("跑酷",), "course1 跑进 1 分 30 秒", "在 course1 跑出 1 分 30 秒以内的个人最好成绩。", "once", 30, True,
     "# 读取 Parkour 的变量 %parkour_player_personal_best_course1_milliseconds%\n"
     "parkour best course1 <= 1:30\n"
     "# 不显示进度：完成前显示 0/1，完成后 1/1\n"
     "progress hidden\n"),
    (("每日", "惩罚"), "一天死亡 10 次", "扣代币的示例：奖励可以是负数，也可以对玩家隐藏。", "daily", -5, True,
     "papi %statistic_deaths% >= 10\n"
     "start period\n"
     "# 只在生存服检查（把 survival 换成你的服务器 ID；删掉这行就是所有服务器）\n"
     "# server survival\n"),
]

# added in jcoin 1.3 (also on existing installs, once): a limited-time task with reward commands
# (tag path, name, description, period, reward, conditions, dates, commands)
EXAMPLES_13 = [
    (("节日",), "圣诞节在线 10 分钟", "限时任务示例：只在每年 12-24 到 12-26 开放，完成后给计分板加分。", "once", 25,
     "# 限时任务：开放日期写在“开放日期”里（这里是每年 12-24~12-26），其它日子玩家看不到，也不检测\n"
     "ajlb statistic_time_played daily >= 12000\n",
     "12-24~12-26",
     "# 完成后在完成任务的服务器上执行（玩家在线时）\n"
     "scoreboard players add {player} points 5\n"
     "tellraw {player} {\"text\":\"圣诞快乐！计分板 points +5\",\"color\":\"gold\"}\n"),
]
