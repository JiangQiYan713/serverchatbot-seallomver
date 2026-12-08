"""Task periods (how often a task can be done again) and the built-in example tasks."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, tzinfo

PERIOD = re.compile(r"once|daily|weekly|monthly|hours:([1-9]\d{0,2})")
PERIOD_NAMES = {"once": "一次性", "daily": "每天", "weekly": "每周", "monthly": "每月"}


def period_name(period: str) -> str:
    if period.startswith("hours:"):
        return f"每 {period[6:]} 小时"
    return PERIOD_NAMES.get(period, period)


def period_key(period: str, now: datetime) -> str:
    """Which round of the task ``now`` falls in; one completion per round."""
    if period == "once":
        return "once"
    if period == "daily":
        return now.strftime("%Y-%m-%d")
    if period == "weekly":
        year, week, _ = now.isocalendar()
        return f"{year}-W{week:02d}"
    if period == "monthly":
        return now.strftime("%Y-%m")
    hours = int(period[6:])
    return f"h{int(now.timestamp() // 3600) // hours}"


def period_start(period: str, now: datetime) -> datetime:
    """When the current round began (once: the epoch)."""
    tz: tzinfo | None = now.tzinfo
    if period == "once":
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
