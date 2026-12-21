"""Task conditions: the text OPs write for each task (only OPs see it).

One condition or setting per line; ``#`` starts a comment; all conditions
must hold at the same check for the task to complete::

    papi %player_level% >= 15                  # a PlaceholderAPI value (of the player, on that server)
    papi %player_world% == world_nether        # text: == != contains
    papi %vault_eco_balance% between 100 500
    ajlb statistic_time_played daily >= 36000  # ajLeaderboards: board, period, the player's score
    parkour finish any 1                       # finished any Parkour course once in this period
    parkour finish course1 3                   # finished course1 three times in this period
    parkour best course1 <= 1:30               # personal best on course1 at most 1 min 30 s
    team contribute >= 500                     # module_social: coins given to one's team in this period
    combo 3 weekly >= 100                      # module_MCwebsite 2.10.0: 多服运算排行榜 (id or name), period, result
    server survival lobby                      # checked only on these servers (default: all)
    start 0                                    # where the progress bar starts (default 0)
    start period                               # count from the value at the first check of the period
    progress hidden                            # no progress shown (0/1 or 1/1)
    progress 2                                 # the progress bar follows condition 2

``parkour best`` reads ``%parkour_player_personal_best_<course>_milliseconds%``
(Parkour by A5H73Y); ``parkour finish`` counts its ParkourFinishEvent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

OPERATORS = (">=", ">", "<=", "<", "==", "!=", "between", "contains")
AJLB_TYPES = ("alltime", "hourly", "daily", "weekly", "monthly", "yearly")
MAX_LINES = 30
_PLACEHOLDER = re.compile(r"%[^%\s]{1,100}%")
_NAME = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_TIME = re.compile(r"(?:(\d+):)?(\d+(?:\.\d+)?)(ms|s|m)?")


class ConditionError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Condition:
    kind: str                  # papi / ajlb / parkour_finish / parkour_best / team_contribute / combo
    op: str
    values: tuple[Any, ...]    # floats, or one string for text comparisons
    placeholder: str = ""      # papi, parkour_best
    board: str = ""            # ajlb, combo (the 多服运算排行榜's id or name)
    period: str = ""           # ajlb, combo
    course: str = ""           # parkour
    line: int = 0

    @property
    def numeric(self) -> bool:
        return all(isinstance(v, float) for v in self.values)

    @property
    def counts_up(self) -> bool:
        """A progress bar makes sense: "at least" a number."""
        return self.op in (">=", ">") and self.numeric and self.kind != "parkour_best"

    def describe(self) -> str:
        what = {"papi": self.placeholder, "ajlb": f"ajlb {self.board} {self.period}",
                "parkour_finish": f"跑酷 {self.course} 完成次数", "parkour_best": f"跑酷 {self.course} 最好成绩(ms)",
                "team_contribute": "团队贡献", "combo": f"多服运算排行 {self.board} {self.period}"}[self.kind]
        return f"{what} {self.op} {' '.join(_fmt(v) for v in self.values)}"


@dataclass(slots=True)
class Rules:
    conditions: list[Condition] = field(default_factory=list)
    servers: tuple[str, ...] = ()
    start: float | str = 0.0           # a number, or "period"
    progress: str | int = "auto"       # "auto", "hidden" or the condition's number (1-based)

    def placeholders(self) -> list[str]:
        return sorted({c.placeholder for c in self.conditions if c.placeholder})

    def boards(self) -> list[tuple[str, str]]:
        return sorted({(c.board, c.period) for c in self.conditions if c.kind == "ajlb"})

    def progress_condition(self) -> int | None:
        """Index of the condition the progress bar follows, or None (0/1 or 1/1)."""
        if self.progress == "hidden":
            return None
        if isinstance(self.progress, int):
            index = self.progress - 1
            return index if 0 <= index < len(self.conditions) and self.conditions[index].counts_up else None
        return next((i for i, c in enumerate(self.conditions) if c.counts_up), None)


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:g}"
    return str(value)


def number(text: Any) -> float | None:
    """A number from a placeholder / score ("1,234.5", "12 级" → 12)."""
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        return float(text)
    match = re.search(r"-?\d+(?:\.\d+)?", str(text).replace(",", ""))
    return float(match.group()) if match else None


def parse_time(text: str) -> float:
    """"1:30", "1:30.5", "90s", "90", "1500ms", "2m" → milliseconds."""
    match = _TIME.fullmatch(text.strip())
    if not match:
        raise ConditionError(f"时间格式无效：{text}（例如 1:30、90s、1500ms）")
    minutes, amount, unit = match.groups()
    value = float(amount)
    if minutes is not None:
        if unit:
            raise ConditionError(f"时间格式无效：{text}")
        return (int(minutes) * 60 + value) * 1000
    return value * {"ms": 1, "s": 1000, "m": 60000, None: 1000}[unit]


def _compare_values(op: str, words: list[str], line: int) -> tuple[Any, ...]:
    if op == "between":
        if len(words) != 2:
            raise ConditionError(f"第 {line} 行：between 后面要写两个数，例如 between 100 500")
        low, high = number(words[0]), number(words[1])
        if low is None or high is None or not re.fullmatch(r"-?[\d.,]+", words[0] + words[1]):
            raise ConditionError(f"第 {line} 行：between 后面要写两个数")
        return (min(low, high), max(low, high))
    if len(words) < 1:
        raise ConditionError(f"第 {line} 行：{op} 后面缺少比较的值")
    text = " ".join(words)
    if op in ("==", "!=", "contains"):
        value = number(text) if re.fullmatch(r"-?\d+(?:\.\d+)?", text) else None
        return (value,) if value is not None and op != "contains" else (text,)
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        raise ConditionError(f"第 {line} 行：{op} 后面要写一个数")
    return (float(text),)


def parse(text: str) -> Rules:
    rules = Rules()
    lines = [(n, raw.split("#", 1)[0].strip()) for n, raw in enumerate(str(text).splitlines(), start=1)]
    lines = [(n, line) for n, line in lines if line]
    if len(lines) > MAX_LINES:
        raise ConditionError(f"最多 {MAX_LINES} 行")
    for n, line in lines:
        words = line.split()
        if _PLACEHOLDER.fullmatch(words[0]):     # 1.7.0: "%player_name% != tax" is short for "papi %player_name% != tax"
            words = ["papi", *words]
        head = words[0].lower()
        if head == "papi":
            if len(words) < 3 or not _PLACEHOLDER.fullmatch(words[1]) or words[2] not in OPERATORS:
                raise ConditionError(f"第 {n} 行：写法是 papi %变量% 比较符 值，比较符可以是 {' '.join(OPERATORS)}")
            rules.conditions.append(Condition("papi", words[2], _compare_values(words[2], words[3:], n),
                                              placeholder=words[1], line=n))
        elif head == "ajlb":
            period = "alltime"
            rest = words[2:]
            if rest and rest[0].lower() in AJLB_TYPES:
                period, rest = rest[0].lower(), rest[1:]
            if len(words) < 2 or not _NAME.fullmatch(words[1]) or not rest or rest[0] not in OPERATORS:
                raise ConditionError(f"第 {n} 行：写法是 ajlb 排行榜名 [周期] 比较符 值，周期可以是 {' '.join(AJLB_TYPES)}")
            values = _compare_values(rest[0], rest[1:], n)
            if not all(isinstance(v, float) for v in values):
                raise ConditionError(f"第 {n} 行：ajlb 只能和数比较")
            rules.conditions.append(Condition("ajlb", rest[0], values, board=words[1], period=period, line=n))
        elif head == "combo":
            period = "alltime"
            rest = words[2:]
            if rest and rest[0].lower() in AJLB_TYPES:
                period, rest = rest[0].lower(), rest[1:]
            if len(words) < 2 or len(words[1]) > 40 or not rest or rest[0] not in OPERATORS:
                raise ConditionError(f"第 {n} 行：写法是 combo 排行榜编号或名称 [周期] 比较符 值，周期可以是 {' '.join(AJLB_TYPES)}")
            values = _compare_values(rest[0], rest[1:], n)
            if not all(isinstance(v, float) for v in values):
                raise ConditionError(f"第 {n} 行：combo 只能和数比较")
            rules.conditions.append(Condition("combo", rest[0], values, board=words[1].lstrip("#"), period=period, line=n))
        elif head == "parkour":
            if len(words) >= 3 and words[1].lower() == "finish" and (_NAME.fullmatch(words[2])):
                count = words[3] if len(words) > 3 else "1"
                if len(words) > 4 or not count.isdigit() or int(count) < 1:
                    raise ConditionError(f"第 {n} 行：写法是 parkour finish 跑酷名|any [次数]")
                rules.conditions.append(Condition("parkour_finish", ">=", (float(count),), course=words[2], line=n))
            elif len(words) == 5 and words[1].lower() == "best" and _NAME.fullmatch(words[2]) and words[3] in ("<=", "<"):
                if words[2].lower() == "any":
                    raise ConditionError(f"第 {n} 行：parkour best 要写具体的跑酷名")
                rules.conditions.append(Condition(
                    "parkour_best", words[3], (parse_time(words[4]),), course=words[2],
                    placeholder=f"%parkour_player_personal_best_{words[2]}_milliseconds%", line=n))
            else:
                raise ConditionError(f"第 {n} 行：写法是 parkour finish 跑酷名|any [次数]，或 parkour best 跑酷名 <= 分:秒")
        elif head == "team":
            if len(words) < 4 or words[1].lower() != "contribute" or words[2] not in (">=", ">", "between", "<=", "<"):
                raise ConditionError(f"第 {n} 行：写法是 team contribute >= 数量（本周期内给自己团队贡献的代币，需要 module_social）")
            values = _compare_values(words[2], words[3:], n)
            if not all(isinstance(v, float) for v in values):
                raise ConditionError(f"第 {n} 行：team contribute 只能和数比较")
            rules.conditions.append(Condition("team_contribute", words[2], values, line=n))
        elif head == "server":
            if len(words) < 2 or not all(_NAME.fullmatch(w) for w in words[1:]):
                raise ConditionError(f"第 {n} 行：写法是 server 服务器ID [服务器ID…]")
            rules.servers = tuple(dict.fromkeys(rules.servers + tuple(words[1:])))
        elif head == "start":
            if len(words) != 2:
                raise ConditionError(f"第 {n} 行：写法是 start 数字 或 start period")
            if words[1].lower() == "period":
                rules.start = "period"
            elif re.fullmatch(r"-?\d+(?:\.\d+)?", words[1]):
                rules.start = float(words[1])
            else:
                raise ConditionError(f"第 {n} 行：start 后面写数字或 period")
        elif head == "progress":
            if len(words) != 2 or not (words[1].lower() in ("hidden", "auto") or words[1].isdigit()):
                raise ConditionError(f"第 {n} 行：写法是 progress hidden / progress auto / progress 条件序号")
            rules.progress = int(words[1]) if words[1].isdigit() else words[1].lower()
        else:
            raise ConditionError(f"第 {n} 行：不认识“{words[0]}”（可以用 papi、ajlb、combo、parkour、team、server、start、progress）")
    if not rules.conditions:
        raise ConditionError("至少要写一个条件（papi、ajlb、combo、parkour 或 team）")
    if isinstance(rules.progress, int) and not (1 <= rules.progress <= len(rules.conditions)):
        raise ConditionError(f"progress {rules.progress}：没有第 {rules.progress} 个条件")
    return rules


def holds(condition: Condition, value: Any) -> bool:
    """``value``: the effective value (a number, or the placeholder's text)."""
    if value is None:
        return False
    if condition.op == "contains":
        return str(condition.values[0]).casefold() in str(value).casefold()
    if condition.op in ("==", "!=") and not condition.numeric:
        same = str(value).strip().casefold() == str(condition.values[0]).strip().casefold()
        return same if condition.op == "==" else not same
    current = number(value)
    if current is None:
        return False
    if condition.op == "between":
        return condition.values[0] <= current <= condition.values[1]
    target = condition.values[0]
    return {">=": current >= target, ">": current > target, "<=": current <= target, "<": current < target,
            "==": current == target, "!=": current != target}[condition.op]


def progress(rules: Rules, effective: list[Any], done: bool) -> dict[str, Any]:
    """{"current", "target", "start"} for the progress bar (0/1 or 1/1 when hidden)."""
    index = rules.progress_condition()
    if index is None:
        return {"current": 1 if done else 0, "target": 1, "start": 0, "hidden": True}
    condition = rules.conditions[index]
    target = condition.values[0] + (1 if condition.op == ">" else 0)
    start = 0.0 if rules.start == "period" or condition.kind == "parkour_finish" else float(rules.start)
    current = number(effective[index])
    current = start if current is None else current
    total = max(1.0, target - start)
    reached = total if done else max(0.0, min(total, current - start))
    return {"current": reached, "target": total, "start": start, "value": current, "hidden": False}
