"""Candle intervals and roll-up of 1-minute bars into longer candles."""

from __future__ import annotations

Bar = tuple[int, float, float, float, float]

# interval -> (seconds per candle, how far back to show for stocks built from our own bars)
INTERVALS: dict[str, tuple[int, int]] = {
    "1m": (60, 6 * 3600),
    "15m": (900, 5 * 86400),
    "1h": (3600, 30 * 86400),
    "1d": (86400, 30 * 86400),
}


def rollup(bars: list[Bar], seconds: int) -> list[Bar]:
    """Merge sorted 1-minute bars into ``seconds``-long candles (open of first, close of last)."""
    out: list[Bar] = []
    for t, o, h, lo, c in bars:
        start = t // seconds * seconds
        if out and out[-1][0] == start:
            pt, po, ph, pl, _ = out[-1]
            out[-1] = (pt, po, max(ph, h), min(pl, lo), c)
        else:
            out.append((start, o, h, lo, c))
    return out
