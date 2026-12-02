"""Small, shared games for Matrix and Minecraft chat."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class GameOptions:
    cooldown_seconds: float = 3
    roll_enabled: bool = True
    roll_sides: int = 6
    coin_enabled: bool = True
    guess_enabled: bool = True
    guess_max: int = 100
    guess_round_seconds: int = 900

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "GameOptions":
        def section(name: str) -> dict[str, Any]:
            value = config.get(name)
            return value if isinstance(value, dict) else {}

        def number(value: Any, default: float, minimum: float, maximum: float, name: str) -> float:
            if value is None:
                return default
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} 必须是数字")
            if not minimum <= value <= maximum:
                raise ValueError(f"{name} 必须在 {minimum}–{maximum} 之间")
            return value

        def flag(value: Any, name: str) -> bool:
            if value is None:
                return True
            if not isinstance(value, bool):
                raise ValueError(f"{name} 必须是 true 或 false")
            return value

        roll, coin, guess = section("roll"), section("coin"), section("guess")
        return cls(
            cooldown_seconds=number(config.get("cooldown_seconds"), 3, 0, 3600, "cooldown_seconds"),
            roll_enabled=flag(roll.get("enabled"), "roll.enabled"),
            roll_sides=int(number(roll.get("sides"), 6, 2, 1000, "roll.sides")),
            coin_enabled=flag(coin.get("enabled"), "coin.enabled"),
            guess_enabled=flag(guess.get("enabled"), "guess.enabled"),
            guess_max=int(number(guess.get("max"), 100, 2, 1_000_000, "guess.max")),
            guess_round_seconds=int(
                number(guess.get("round_minutes"), 15, 1, 1440, "guess.round_minutes") * 60
            ),
        )


@dataclass(slots=True)
class GuessRound:
    answer: int
    started_at: float
    attempts: int = 0


class GameManager:
    def __init__(self, options: GameOptions | None = None) -> None:
        self.options = options or GameOptions()
        self.rounds: dict[str, GuessRound] = {}
        self.last_action: dict[str, float] = {}

    def help_text(self) -> str:
        options = self.options
        lines = ["🎲 跨服小游戏"]
        if options.roll_enabled:
            lines.append(f"#game roll  掷一枚 {options.roll_sides} 面骰")
        if options.coin_enabled:
            lines.append("#game coin  抛硬币")
        if options.guess_enabled:
            lines.extend([
                f"#game guess start  开始一局 1–{options.guess_max} 猜数字",
                "#game guess <数字>  参与猜数字",
                "#game guess status  查看本组进度",
            ])
        lines.append("聊天室用 #game，游戏里也可直接输入 #game；两边参与同一局。")
        return "\n".join(lines)

    def play(self, group: str, actor_id: str, actor_name: str, text: str) -> tuple[str, bool]:
        """Return (response, broadcast). Help/errors are private to the caller."""
        options = self.options
        parts = text.strip().split()
        if len(parts) < 2 or parts[1].casefold() in {"help", "帮助"}:
            return self.help_text(), False
        action = parts[1].casefold()
        now = time.monotonic()
        key = f"{group}:{actor_id}"
        top = options.guess_max
        if action == "guess" and not options.guess_enabled:
            return self.help_text(), False
        if action == "guess" and len(parts) >= 3 and parts[2].casefold() == "status":
            round_ = self._active_round(group, now)
            return (
                f"🎯 本组正在猜 1–{top}，已猜 {round_.attempts} 次。" if round_
                else "🎯 本组暂无猜数字游戏，发送 #game guess start 开局。",
                False,
            )
        if now - self.last_action.get(key, -1e9) < options.cooldown_seconds:
            return f"⏳ 操作太快，请 {options.cooldown_seconds:g} 秒后再试。", False
        if action == "roll" and len(parts) == 2 and options.roll_enabled:
            self.last_action[key] = now
            return f"🎲 {actor_name} 掷出了 {secrets.randbelow(options.roll_sides) + 1} 点。", True
        if action == "coin" and len(parts) == 2 and options.coin_enabled:
            self.last_action[key] = now
            side = ("正面", "反面")[secrets.randbelow(2)]
            return f"🪙 {actor_name} 抛出硬币：{side}。", True
        if action == "guess" and len(parts) == 3:
            if parts[2].casefold() == "start":
                if self._active_round(group, now):
                    return "🎯 本组已有一局进行中，发送 #game guess status 查看。", False
                self.last_action[key] = now
                self.rounds[group] = GuessRound(secrets.randbelow(top) + 1, now)
                minutes = options.guess_round_seconds // 60
                return (
                    f"🎯 {actor_name} 开始了猜数字！范围 1–{top}，"
                    f"{minutes} 分钟内发送 #game guess <数字>。",
                    True,
                )
            if not parts[2].isdigit() or not 1 <= int(parts[2]) <= top:
                return f"请输入 1–{top} 的整数，例如 #game guess {max(1, top // 2)}。", False
            round_ = self._active_round(group, now)
            if round_ is None:
                return "🎯 本组暂无猜数字游戏，发送 #game guess start 开局。", False
            self.last_action[key] = now
            value = int(parts[2])
            round_.attempts += 1
            if value == round_.answer:
                del self.rounds[group]
                return f"🎉 {actor_name} 猜中了 {value}！本局共猜 {round_.attempts} 次。", True
            hint = "大了" if value > round_.answer else "小了"
            return f"🎯 {actor_name} 猜 {value}：{hint}！", True
        return self.help_text(), False

    def _active_round(self, group: str, now: float) -> GuessRound | None:
        round_ = self.rounds.get(group)
        if round_ and now - round_.started_at >= self.options.guess_round_seconds:
            self.rounds.pop(group, None)
            return None
        return round_
