"""Formulas of 多服运算排行榜 (2.10.0): read-only arithmetic over ajLeaderboards scores.

One formula is a few lines. Every line is an expression, optionally named (``name = expression``);
later lines may use the names of earlier ones, and the last line is the player's result::

    level = [survival:player_level]
    time  = [survival:statistic_time_played] + [skyblock:statistic_time_played]
    2 ^ level / time

``[server:board]`` is the player's score on that server's ajLeaderboards board (for the period
shown; a player not on the board counts 0). Operators: + - * / ^ (power, right to left), unary -,
n! (factorial, n a whole number 0–170), parentheses. Functions: sqrt abs min max floor ceil round
log (base 10) ln exp. Constants: pi, e, and plain numbers. A player whose result cannot be worked
out (division by zero, the square root of a negative number…) is left off the board.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Callable

MAX_TEXT = 2000
MAX_LINES = 20
MAX_REFS = 16
MAX_DEPTH = 60
MAX_FACTORIAL = 170

REF = re.compile(r"\[\s*([A-Za-z0-9_.\-]{1,64})\s*:\s*([A-Za-z0-9_.\-]{1,100})\s*\]")
_TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<number>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<ref>\[[^\]\n]*\])
  | (?P<name>[A-Za-z_一-鿿][A-Za-z0-9_一-鿿]*)
  | (?P<op>[-+*/^!(),=×÷])
""", re.VERBOSE)
FUNCTIONS: dict[str, tuple[int, int, Callable[..., float]]] = {
    "sqrt": (1, 1, math.sqrt), "abs": (1, 1, abs), "floor": (1, 1, math.floor), "ceil": (1, 1, math.ceil),
    "round": (1, 2, lambda x, d=0: round(x, int(d))), "log": (1, 1, math.log10), "ln": (1, 1, math.log),
    "exp": (1, 1, math.exp), "min": (1, 16, min), "max": (1, 16, max),
}
CONSTANTS = {"pi": math.pi, "e": math.e}


class FormulaError(ValueError):
    """A formula that cannot be used; the message says where (第几行)."""


@dataclass(frozen=True, slots=True)
class Formula:
    text: str
    lines: tuple[tuple[str | None, Any], ...]     # (name or None, expression tree)
    refs: tuple[tuple[str, str], ...]              # (server, board), in order of appearance

    @property
    def servers(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(server for server, _board in self.refs))

    def evaluate(self, scores: dict[tuple[str, str], float]) -> float | None:
        """The result for one player (``scores``: (server, board) → score; missing ones are 0),
        or None when it cannot be worked out."""
        names: dict[str, float] = {}
        value = 0.0
        try:
            for name, tree in self.lines:
                value = _eval(tree, scores, names)
                if name is not None:
                    names[name] = value
        except (ArithmeticError, ValueError, TypeError):
            return None
        return value if math.isfinite(value) else None

    def render(self, label: Callable[[str, str], str]) -> str:
        """The text with every ``[server:board]`` replaced by ``label(server, board)``."""
        return REF.sub(lambda m: label(m.group(1), m.group(2)), self.text)


def _eval(node: Any, scores: dict[tuple[str, str], float], names: dict[str, float]) -> float:
    kind = node[0]
    if kind == "num":
        return node[1]
    if kind == "ref":
        return float(scores.get(node[1], 0.0))
    if kind == "var":
        return names[node[1]]
    if kind == "neg":
        return -_eval(node[1], scores, names)
    if kind == "fact":
        n = _eval(node[1], scores, names)
        if n != int(n) or not 0 <= n <= MAX_FACTORIAL:
            raise ValueError("factorial")
        return float(math.factorial(int(n)))
    if kind == "call":
        _low, _high, function = FUNCTIONS[node[1]]
        return float(function(*(_eval(arg, scores, names) for arg in node[2])))
    left, right = _eval(node[1], scores, names), _eval(node[2], scores, names)
    if kind == "+":
        return left + right
    if kind == "-":
        return left - right
    if kind == "*":
        return left * right
    if kind == "/":
        return left / right
    # "^": math.pow raises on overflow and on a negative base with a fractional exponent
    return math.pow(left, right)


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]], line: int, known: set[str], refs: list[tuple[str, str]]):
        self.tokens, self.pos, self.line, self.known, self.refs = tokens, 0, line, known, refs
        self.depth = 0

    def error(self, message: str) -> FormulaError:
        return FormulaError(f"第 {self.line} 行：{message}")

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self, value: str | None = None) -> tuple[str, str]:
        token = self.peek()
        if token is None or (value is not None and token[1] != value):
            raise self.error(f"缺少“{value}”" if value else "算式不完整")
        self.pos += 1
        return token

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise self.error("括号或运算嵌套太深")

    def expression(self) -> Any:
        self.enter()
        node = self.term()
        while (token := self.peek()) and token[1] in "+-":
            self.pos += 1
            node = (token[1], node, self.term())
        self.depth -= 1
        return node

    def term(self) -> Any:
        node = self.unary()
        while (token := self.peek()) and token[1] in ("*", "/", "×", "÷"):
            self.pos += 1
            node = ("*" if token[1] in "*×" else "/", node, self.unary())
        return node

    def unary(self) -> Any:
        token = self.peek()
        if token and token[1] in "+-":
            self.pos += 1
            self.enter()
            inner = self.unary()
            self.depth -= 1
            return ("neg", inner) if token[1] == "-" else inner
        return self.power()

    def power(self) -> Any:
        base = self.postfix()
        if (token := self.peek()) and token[1] == "^":
            self.pos += 1
            self.enter()
            exponent = self.unary()      # right to left: 2^3^2 = 2^(3^2); 2^-1 works
            self.depth -= 1
            return ("^", base, exponent)
        return base

    def postfix(self) -> Any:
        node = self.primary()
        while (token := self.peek()) and token[1] == "!":
            self.pos += 1
            node = ("fact", node)
        return node

    def primary(self) -> Any:
        kind, value = self.take()
        if kind == "number":
            return ("num", float(value))
        if kind == "ref":
            match = REF.fullmatch(value)
            if match is None:
                raise self.error(f"{value} 的写法是 [服务器ID:排行榜名]")
            key = (match.group(1), match.group(2))
            if key not in self.refs:
                self.refs.append(key)
            return ("ref", key)
        if kind == "name":
            lower = value.lower()
            if (token := self.peek()) and token[1] == "(":
                if lower not in FUNCTIONS:
                    raise self.error(f"没有函数 {value}（可以用 {' '.join(FUNCTIONS)}）")
                self.pos += 1
                args = [self.expression()]
                while (token := self.peek()) and token[1] == ",":
                    self.pos += 1
                    args.append(self.expression())
                self.take(")")
                low, high, _function = FUNCTIONS[lower]
                if not low <= len(args) <= high:
                    raise self.error(f"{lower} 的参数个数不对")
                return ("call", lower, tuple(args))
            if value in self.known:
                return ("var", value)
            if lower in CONSTANTS:
                return ("num", CONSTANTS[lower])
            raise self.error(f"不认识“{value}”：先在前面的行里定义它（{value} = …），或写成 [服务器ID:排行榜名]")
        if value == "(":
            node = self.expression()
            self.take(")")
            return node
        raise self.error(f"这里不能是“{value}”")


def _tokens(text: str, line: int) -> list[tuple[str, str]]:
    tokens, pos = [], 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None:
            raise FormulaError(f"第 {line} 行：不认识“{text[pos]}”")
        pos = match.end()
        if match.lastgroup != "space":
            tokens.append((str(match.lastgroup), match.group()))
    return tokens


def parse(text: str) -> Formula:
    text = str(text or "").replace("\r\n", "\n").strip()
    if not text:
        raise FormulaError("公式不能为空")
    if len(text) > MAX_TEXT:
        raise FormulaError(f"公式最多 {MAX_TEXT} 个字")
    rows = [(n, raw.split("#", 1)[0].strip()) for n, raw in enumerate(text.split("\n"), start=1)]
    rows = [(n, row) for n, row in rows if row]
    if not rows:
        raise FormulaError("公式不能为空")
    if len(rows) > MAX_LINES:
        raise FormulaError(f"公式最多 {MAX_LINES} 行")
    known: set[str] = set()
    refs: list[tuple[str, str]] = []
    lines: list[tuple[str | None, Any]] = []
    for n, row in rows:
        tokens = _tokens(row, n)
        name = None
        if len(tokens) >= 2 and tokens[0][0] == "name" and tokens[1][1] == "=":
            name = tokens[0][1]
            if name.lower() in FUNCTIONS or name.lower() in CONSTANTS:
                raise FormulaError(f"第 {n} 行：{name} 是内置的名字，换一个")
            tokens = tokens[2:]
        if any(t[1] == "=" for t in tokens):
            raise FormulaError(f"第 {n} 行：一行只能有一个“名字 =”")
        parser = _Parser(tokens, n, known, refs)
        tree = parser.expression()
        if parser.peek() is not None:
            raise FormulaError(f"第 {n} 行：“{parser.peek()[1]}”前面缺少运算符")
        if name is not None:
            known.add(name)
        lines.append((name, tree))
    if not refs:
        raise FormulaError("公式里至少要有一个 [服务器ID:排行榜名]")
    if len(refs) > MAX_REFS:
        raise FormulaError(f"最多引用 {MAX_REFS} 个排行榜")
    return Formula(text, tuple(lines), tuple(refs))


def format_value(value: float, decimals: int) -> str:
    return f"{value:,.{max(0, min(6, decimals))}f}"
