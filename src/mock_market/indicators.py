"""Technical indicators as small pure functions over lists of floats (oldest first).

Each returns ``None`` when there isn't enough history, so strategies can simply wait.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence

Candle = tuple[int, float, float, float, float]  # (unix time, open, high, low, close)


def sma(xs: Sequence[float], n: int) -> float | None:
    if n <= 0 or len(xs) < n:
        return None
    return sum(xs[-n:]) / n


def ema_series(xs: Sequence[float], n: int) -> list[float]:
    """Exponential moving average, seeded with the SMA of the first ``n`` values."""
    if len(xs) < n:
        return []
    k = 2 / (n + 1)
    out = [sum(xs[:n]) / n]
    for x in xs[n:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def rsi(xs: Sequence[float], n: int = 14) -> float | None:
    """Wilder's RSI of the last value (0-100), smoothed over all the history given."""
    if len(xs) < n + 1:
        return None
    deltas = [b - a for a, b in itertools.pairwise(xs)]
    avg_g = sum(max(d, 0.0) for d in deltas[:n]) / n
    avg_l = sum(max(-d, 0.0) for d in deltas[:n]) / n
    for d in deltas[n:]:
        avg_g = (avg_g * (n - 1) + max(d, 0.0)) / n
        avg_l = (avg_l * (n - 1) + max(-d, 0.0)) / n
    if avg_l == 0:
        return 100.0 if avg_g > 0 else 50.0
    return 100 - 100 / (1 + avg_g / avg_l)


def macd(xs: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[float, float] | None:
    """(MACD line, signal line) of the last value."""
    if len(xs) < slow + signal:
        return None
    ef, es = ema_series(xs, fast), ema_series(xs, slow)
    line = [f - s for f, s in zip(ef[slow - fast :], es, strict=True)]
    sig = ema_series(line, signal)
    return line[-1], sig[-1]


def bollinger(xs: Sequence[float], n: int = 20, k: float = 2.0) -> tuple[float, float, float] | None:
    """(lower, middle, upper) band of the last ``n`` values."""
    if len(xs) < n:
        return None
    w = xs[-n:]
    mid = sum(w) / n
    sd = math.sqrt(sum((x - mid) ** 2 for x in w) / n)
    return mid - k * sd, mid, mid + k * sd


def atr(candles: Sequence[Candle], n: int = 20) -> float | None:
    """Average true range over the last ``n`` candles."""
    if len(candles) < n + 1:
        return None
    trs = []
    for prev, cur in zip(candles[-n - 1 : -1], candles[-n:], strict=True):
        _, _, h, lo, _ = cur
        pc = prev[4]
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    return sum(trs) / n


def donchian(candles: Sequence[Candle], n: int) -> tuple[float, float] | None:
    """(lowest low, highest high) of the ``n`` candles *before* the last one."""
    if len(candles) < n + 1:
        return None
    window = candles[-n - 1 : -1]
    return min(c[3] for c in window), max(c[2] for c in window)


def ret(xs: Sequence[float], n: int) -> float | None:
    """Simple return over the last ``n`` periods."""
    if len(xs) < n + 1 or xs[-n - 1] <= 0:
        return None
    return xs[-1] / xs[-n - 1] - 1


def volatility(xs: Sequence[float], n: int, periods_per_year: int) -> float | None:
    """Annualised standard deviation of the last ``n`` simple returns."""
    if len(xs) < n + 1:
        return None
    rs = [b / a - 1 for a, b in zip(xs[-n - 1 : -1], xs[-n:], strict=True) if a > 0]
    if len(rs) < 2:
        return None
    m = sum(rs) / len(rs)
    var = sum((r - m) ** 2 for r in rs) / (len(rs) - 1)
    return math.sqrt(var) * math.sqrt(periods_per_year)
