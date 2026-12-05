"""What a strategy sees (``Ctx``), what it returns (``Action``s), and shared helpers.

Strategies are plain functions ``decide(ctx) -> list[Action]``. They never touch the database or the
network: the engine builds the context, runs the function and executes the actions through the same
``Trader`` humans use, so bots pay the same fees and follow the same rules.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from ..assets import BY_SYMBOL
from ..indicators import Candle

ActionKind = Literal["buy", "sell", "limit_buy", "limit_sell", "cancel"]


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    symbol: str = ""
    usd: float | None = None  # market buy: how many dollars to spend
    qty: Decimal | None = None  # sells and limit orders: how many units
    price: float | None = None  # limit price
    order_id: int | None = None  # cancel
    reason: str = ""


@dataclass
class Ctx:
    now: datetime
    market_open: bool
    cash: float  # available (not held by open orders)
    equity: float
    positions: dict[str, Decimal]  # free quantity (not held by open sell orders)
    open_orders: list[dict[str, Any]]
    state: dict[str, Any]
    prices: dict[str, float]
    changes: dict[str, float]  # % change vs 24 h ago (crypto) or previous close (stocks)
    history: Callable[[str, str], list[Candle]]
    fear_greed: tuple[int, str] | None = None
    status: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def price(self, symbol: str) -> float | None:
        return self.prices.get(symbol)

    def tradable(self, symbol: str) -> bool:
        a = BY_SYMBOL.get(symbol)
        if a is None or self.price(symbol) is None:
            return False
        return a.kind == "crypto" or self.market_open

    def value(self, symbol: str) -> float:
        p = self.price(symbol)
        return 0.0 if p is None else float(self.positions.get(symbol, Decimal(0))) * p

    def held(self, symbol: str, min_usd: float = 1.0) -> bool:
        return self.value(symbol) >= min_usd

    def held_symbols(self) -> list[str]:
        return [s for s in self.positions if self.held(s)]

    def candles(self, symbol: str, frame: str) -> list[Candle]:
        """History with the live price as the latest close: the running candle is updated, or one is
        appended when the history ends before today (daily stock bars)."""
        cs = list(self.history(symbol, frame))
        p = self.price(symbol)
        if not cs or p is None:
            return cs
        t, o, h, lo, _ = cs[-1]
        step = {"1h": 3600, "4h": 14400}.get(frame, 86400)
        if self.now.timestamp() < t + step:
            cs[-1] = (t, o, max(h, p), min(lo, p), p)
        else:
            cs.append((int(self.now.timestamp()) // step * step, p, p, p, p))
        return cs

    def closes(self, symbol: str, frame: str) -> list[float]:
        return [c[4] for c in self.candles(symbol, frame)]


Decide = Callable[[Ctx], list[Action]]


@dataclass(frozen=True)
class BotSpec:
    key: str
    name: str  # contains a space, so it can never collide with a human username
    emoji: str
    color: str
    style: str
    tagline: str
    rules: tuple[str, ...]
    why: str
    risks: str
    source: str
    universe: tuple[str, ...]
    frames: tuple[str, ...]
    every_s: int
    decide: Decide


# --- helpers ------------------------------------------------------------------------------------------


def sell_all(ctx: Ctx, symbol: str, reason: str) -> list[Action]:
    q = ctx.positions.get(symbol, Decimal(0))
    if q <= 0 or not ctx.tradable(symbol) or ctx.value(symbol) < 1:
        return []
    return [Action("sell", symbol, qty=q, reason=reason)]


def buy(ctx: Ctx, symbol: str, usd: float, reason: str) -> list[Action]:
    if usd < 5 or not ctx.tradable(symbol):
        return []
    return [Action("buy", symbol, usd=usd, reason=reason)]


def rebalance(
    ctx: Ctx,
    weights: dict[str, float],
    reason: str,
    band: float = 0.02,
    manage: tuple[str, ...] | None = None,
) -> list[Action]:
    """Move towards target weights of equity. Symbols in ``manage`` (default: currently held plus
    targets) that are missing from ``weights`` are sold. A leg is traded only when it is off by more
    than ``band`` of equity and its market is open."""
    eq = ctx.equity
    if eq <= 0:
        return []
    names = set(weights) | set(manage if manage is not None else ctx.held_symbols())
    sells: list[Action] = []
    buys: list[Action] = []
    for sym in sorted(names):
        if not ctx.tradable(sym):
            continue
        target = max(0.0, weights.get(sym, 0.0)) * eq
        cur = ctx.value(sym)
        diff = target - cur
        if abs(diff) < max(band * eq, 25):
            continue
        p = ctx.price(sym)
        assert p is not None
        if diff < 0:
            held = ctx.positions.get(sym, Decimal(0))
            q = held if target < 1 else min(held, Decimal(str(round(-diff / p, 8))))
            if q > 0:
                sells.append(Action("sell", sym, qty=q, reason=reason))
        else:
            buys.append(Action("buy", sym, usd=diff, reason=reason))
    return sells + buys


def period_key(now: datetime, period: str) -> str:
    if period == "day":
        return now.strftime("%Y-%m-%d")
    if period == "week":
        y, w, _ = now.isocalendar()
        return f"{y}-W{w:02d}"
    return now.strftime("%Y-%m")


def pct(x: float) -> str:
    return f"{x * 100:+.1f}%"
