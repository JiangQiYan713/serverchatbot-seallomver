"""Splitting a red packet: ``even`` (equal shares, the remainder to the first
ones) or ``random`` (normal around the mean with a standard deviation, every
share at least 1, the shares adding up exactly to the total)."""
from __future__ import annotations

import random


def split(total: int, count: int, mode: str, sigma: float, rng: random.Random | None = None) -> list[int]:
    if count < 1 or total < count:
        raise ValueError("每份至少 1 个：总金额不能少于份数")
    if mode == "even":
        base, rest = divmod(total, count)
        return [base + (1 if i < rest else 0) for i in range(count)]
    if mode != "random":
        raise ValueError("红包类型只能是 even 或 random")
    rng = rng or random.SystemRandom()
    mean = total / count
    sigma = max(0.0, float(sigma))
    raw = [max(1e-9, rng.gauss(mean, sigma)) for _ in range(count)]
    spare = total - count                         # what goes beyond the 1 every share gets
    weights = [max(0.0, value - 1) for value in raw]
    weight = sum(weights) or float(count)
    if not sum(weights):
        weights = [1.0] * count
    exact = [spare * w / weight for w in weights]
    shares = [int(x) for x in exact]
    # largest remainders get the coins lost to rounding
    for index in sorted(range(count), key=lambda i: exact[i] - shares[i], reverse=True)[:spare - sum(shares)]:
        shares[index] += 1
    result = [1 + s for s in shares]
    rng.shuffle(result)
    return result
