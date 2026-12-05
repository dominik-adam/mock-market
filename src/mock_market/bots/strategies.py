"""The bot roster: 20 strategies from published trading research, plus one hamster.

Every bot starts with the same $100,000, trades through the same order book rules and fees as humans,
and can only go long (no shorting or leverage). The texts here are shown on each bot's public page.
"""

from __future__ import annotations

import random
from datetime import datetime
from decimal import Decimal

from ..assets import CRYPTO, STOCKS
from ..indicators import atr, bollinger, donchian, macd, ret, rsi, sma, volatility
from .base import Action, BotSpec, Ctx, buy, pct, period_key, rebalance, sell_all

ALL_CRYPTO = tuple(a.symbol for a in CRYPTO)
SINGLE_STOCKS = tuple(a.symbol for a in STOCKS if not a.etf)


def _vol(ctx: Ctx, sym: str, n: int = 60) -> float | None:
    from ..assets import BY_SYMBOL

    per_year = 365 if BY_SYMBOL[sym].kind == "crypto" else 252
    return volatility(ctx.closes(sym, "1d"), n, per_year)


def _days(ctx: Ctx, sym: str, crypto_days: int, stock_days: int) -> int:
    from ..assets import BY_SYMBOL

    return crypto_days if BY_SYMBOL[sym].kind == "crypto" else stock_days


# --- passive -----------------------------------------------------------------------------------------


def index_monk(ctx: Ctx) -> list[Action]:
    if ctx.cash < 500:
        ctx.status = "Fully invested in VOO. Buy and hold means doing nothing, so that's what I'm doing."
        return []
    if not ctx.tradable("VOO"):
        ctx.status = "Waiting for the US market to open to buy the S&P 500 (VOO)."
        return []
    ctx.status = "Putting all the cash into VOO, then holding it forever."
    return buy(ctx, "VOO", ctx.cash * 0.995, "Buy and hold the S&P 500")


def diamond_hands(ctx: Ctx) -> list[Action]:
    if ctx.cash < 500:
        ctx.status = "Holding 60% Bitcoin / 40% Ether. Never selling."
        return []
    ctx.status = "Buying 60% BTC and 40% ETH, then holding through everything."
    return buy(ctx, "BTC", ctx.cash * 0.597, "HODL: 60% Bitcoin") + buy(ctx, "ETH", ctx.cash * 0.398, "HODL: 40% Ether")


def steady_stacker(ctx: Ctx) -> list[Action]:
    today = period_key(ctx.now, "day")
    n = int(ctx.state.get("buys", 0))
    if ctx.state.get("day") == today:
        ctx.status = f"Today's $1,000 of Bitcoin is bought ({n} daily buys so far). Same again tomorrow."
        return []
    if ctx.cash < 1000:
        ctx.status = f"All cash invested after {n} daily buys. Now just holding."
        return []
    ctx.state.update(day=today, buys=n + 1)
    ctx.status = f"Daily buy #{n + 1}: $1,000 of Bitcoin, whatever the price."
    return buy(ctx, "BTC", 1000, f"Dollar-cost averaging, buy #{n + 1}")


REBALANCER_W = {"VTI": 0.40, "QQQ": 0.20, "GLD": 0.20, "BTC": 0.20}


def rebalancer(ctx: Ctx) -> list[Action]:
    drift = max(abs(ctx.value(s) / ctx.equity - w) for s, w in REBALANCER_W.items()) if ctx.equity else 0
    mix = ", ".join(f"{s} {ctx.value(s) / ctx.equity * 100:.0f}%" for s in REBALANCER_W) if ctx.equity else ""
    if drift <= 0.05:
        ctx.status = f"Within the 5-point bands ({mix}). No trade needed."
        return []
    ctx.status = f"A weight drifted {drift * 100:.0f} points from target ({mix}): rebalancing."
    if not ctx.market_open:
        ctx.status += " Stock legs wait for the US market to open."
    return rebalance(ctx, REBALANCER_W, "Rebalance to 40/20/20/20", band=0.01)


# --- trend following -----------------------------------------------------------------------------------

TURTLE_COINS = ("BTC", "ETH", "SOL", "BNB", "XRP", "ADA")


def turtle(ctx: Ctx) -> list[Action]:
    acts: list[Action] = []
    holding = []
    for sym in TURTLE_COINS:
        cs = ctx.candles(sym, "1d")
        entry, exit_, a, p = donchian(cs, 20), donchian(cs, 10), atr(cs, 20), ctx.price(sym)
        if entry is None or exit_ is None or a is None or p is None or a <= 0:
            continue
        if ctx.held(sym, 50):
            if p < exit_[0]:
                acts += sell_all(ctx, sym, f"Exit: fell below the 10-day low ({exit_[0]:,.4g})")
            else:
                holding.append(sym)
        elif p > entry[1]:
            # Turtle sizing: one unit risks 1% of equity per 1 ATR of movement; cap 20% per coin.
            usd = min(0.01 * ctx.equity / a * p, 0.20 * ctx.equity)
            acts += buy(ctx, sym, usd, f"Breakout above the 20-day high ({entry[1]:,.4g}), 1 ATR = {a:,.4g}")
    ctx.status = (
        f"Riding trends in {', '.join(holding)}. " if holding else "No open trends. "
    ) + "Watching for closes above 20-day highs."
    return acts


GC_COINS = ("BTC", "ETH", "SOL", "BNB", "XRP")


def golden_cross(ctx: Ctx) -> list[Action]:
    on, have_data = [], []
    for sym in GC_COINS:
        cl = ctx.closes(sym, "1d")
        fast, slow = sma(cl, 50), sma(cl, 200)
        if fast is None or slow is None:
            continue
        have_data.append(sym)
        if fast > slow:
            on.append(sym)
    w = {s: 0.195 for s in on}
    ctx.status = (
        f"Golden cross (50-day above 200-day) in {', '.join(on)}; the rest sits in cash."
        if on
        else "Every coin is in a death cross (50-day below 200-day). Staying in cash."
    )
    return rebalance(ctx, w, "50/200-day moving-average signal", band=0.03, manage=tuple(have_data))


def momentum_rotator(ctx: Ctx) -> list[Action]:
    week = period_key(ctx.now, "week")
    if ctx.state.get("week") == week and ctx.held_symbols():
        ctx.status = f"Holding this week's winners: {', '.join(ctx.held_symbols())}. Next rotation on Monday."
        return []
    scores = {s: r for s in ALL_CRYPTO if (r := ret(ctx.closes(s, "1d"), 30)) is not None}
    if len(scores) < 5:
        ctx.status = "Waiting for price history."
        return []
    top = [s for s in sorted(scores, key=lambda s: scores[s], reverse=True)[:3] if scores[s] > 0]
    ctx.state["week"] = week
    if not top:
        ctx.status = "No coin went up over the last 30 days. Sitting in cash this week."
    else:
        ctx.status = "This week's top 30-day performers: " + ", ".join(f"{s} {pct(scores[s])}" for s in top)
    return rebalance(ctx, {s: 0.33 for s in top}, "Weekly rotation into the 3 strongest coins", 0.01, ALL_CRYPTO)


def dual_momentum(ctx: Ctx) -> list[Action]:
    month = period_key(ctx.now, "month")
    if ctx.state.get("month") == month:
        ctx.status = f"This month's pick is {ctx.state.get('pick', '?')}. Next decision on the 1st."
        return []
    rs = {s: r for s in ("SPY", "QQQ", "IWM") if (r := ret(ctx.closes(s, "1d"), 252)) is not None}
    if len(rs) < 3:
        ctx.status = "Waiting for a year of daily stock history."
        return []
    if not ctx.market_open:
        ctx.status = "New month: waiting for the US market to open to decide."
        return []
    best = max(rs, key=lambda s: rs[s])
    pick = best if rs[best] > 0 else "GLD"
    ctx.state.update(month=month, pick=pick)
    summary = ", ".join(f"{s} {pct(r)}" for s, r in rs.items())
    ctx.status = f"12-month returns: {summary}. Holding {pick} this month."
    why = f"Best 12-month return ({pct(rs[best])})" if pick == best else "Nothing beat cash: hide in gold"
    return rebalance(ctx, {pick: 0.99}, why, 0.01, ("SPY", "QQQ", "IWM", "GLD"))


TSMOM = ("SPY", "QQQ", "GLD", "BTC", "ETH")


def trend_surfer(ctx: Ctx) -> list[Action]:
    w: dict[str, float] = {}
    known, notes = [], []
    for sym in TSMOM:
        cl = ctx.closes(sym, "1d")
        r = ret(cl, _days(ctx, sym, 180, 126))
        v = _vol(ctx, sym)
        if r is None or v is None or v <= 0:
            continue
        known.append(sym)
        notes.append(f"{sym} {pct(r)}")
        if r > 0:
            w[sym] = min(0.35, 0.10 / v)  # each position sized to ~10% annual volatility
    total = sum(w.values())
    if total > 1:
        w = {s: x / total for s, x in w.items()}
    if not known:
        ctx.status = "Waiting for price history."
        return []
    ctx.status = f"6-month trends: {', '.join(notes)}. Long the risers, sized by volatility."
    return rebalance(ctx, w, "Time-series momentum, volatility-scaled", 0.03, tuple(known))


MACD_COINS = ("BTC", "ETH", "SOL", "XRP", "ADA")


def macd_crosser(ctx: Ctx) -> list[Action]:
    acts: list[Action] = []
    bull = []
    for sym in MACD_COINS:
        m = macd(ctx.closes(sym, "4h"))
        if m is None:
            continue
        line, sig = m
        if line > sig:
            bull.append(sym)
            if not ctx.held(sym, 50):
                acts += buy(ctx, sym, min(0.19 * ctx.equity, ctx.cash), "MACD crossed above its signal line (4h)")
        elif ctx.held(sym, 50):
            acts += sell_all(ctx, sym, "MACD crossed below its signal line (4h)")
    ctx.status = f"Bullish MACD on 4h candles: {', '.join(bull) or 'none'}."
    return acts


def breakout_hunter(ctx: Ctx) -> list[Action]:
    acts: list[Action] = []
    peaks: dict[str, float] = ctx.state.setdefault("peaks", {})
    held = []
    for sym in ALL_CRYPTO:
        p = ctx.price(sym)
        if p is None:
            continue
        if ctx.held(sym, 50):
            peak = max(peaks.get(sym, p), p)
            peaks[sym] = peak
            if p < peak * 0.92:
                acts += sell_all(ctx, sym, f"Trailing stop: 8% below the peak of {peak:,.4g}")
                peaks.pop(sym, None)
            else:
                held.append(sym)
    for sym in ALL_CRYPTO:
        if len(held) >= 5:
            break
        p = ctx.price(sym)
        ch = donchian(ctx.candles(sym, "1h"), 168)
        if p is None or ch is None or ctx.held(sym, 50) or sym in held:
            continue
        if p > ch[1]:
            acts += buy(ctx, sym, min(0.15 * ctx.equity, ctx.cash), f"New 7-day high above {ch[1]:,.4g}")
            peaks[sym] = p
            held.append(sym)
    ctx.status = f"Holding {', '.join(held) or 'nothing'}; each protected by an 8% trailing stop."
    return acts


# --- mean reversion ------------------------------------------------------------------------------------

RSI2_ETFS = ("SPY", "QQQ", "IWM", "DIA")


def rsi_sniper(ctx: Ctx) -> list[Action]:
    acts: list[Action] = []
    notes = []
    for sym in RSI2_ETFS:
        cl, p = ctx.closes(sym, "1d"), ctx.price(sym)
        s200, s5, r2 = sma(cl, 200), sma(cl, 5), rsi(cl[-100:], 2)
        if p is None or s200 is None or s5 is None or r2 is None:
            continue
        notes.append(f"{sym} RSI(2) {r2:.0f}")
        if ctx.held(sym, 50):
            if p > s5:
                acts += sell_all(ctx, sym, "Bounced back above the 5-day average: take the profit")
        elif p > s200 and r2 < 10:
            acts += buy(ctx, sym, min(0.24 * ctx.equity, ctx.cash), f"Oversold in an uptrend: RSI(2) = {r2:.1f}")
    if not notes:
        ctx.status = "Waiting for daily stock history."
    else:
        ctx.status = f"{', '.join(notes)}. Buying below 10, only above the 200-day average."
        if not ctx.market_open:
            ctx.status += " Market closed."
    return acts


BB_COINS = ("BTC", "ETH", "SOL", "BNB", "XRP", "DOGE")


def band_bouncer(ctx: Ctx) -> list[Action]:
    acts: list[Action] = []
    entries: dict[str, float] = ctx.state.setdefault("entries", {})
    for sym in BB_COINS:
        b, p = bollinger(ctx.closes(sym, "1h"), 20, 2.0), ctx.price(sym)
        if b is None or p is None:
            continue
        lower, mid, _ = b
        if ctx.held(sym, 50):
            entry = entries.get(sym, p)
            if p >= mid:
                acts += sell_all(ctx, sym, "Back to the middle band: take the bounce")
                entries.pop(sym, None)
            elif p < entry * 0.94:
                acts += sell_all(ctx, sym, "Stop-loss: 6% below entry")
                entries.pop(sym, None)
        elif p < lower:
            acts += buy(ctx, sym, min(0.15 * ctx.equity, ctx.cash), "Closed below the lower Bollinger band (1h)")
            entries[sym] = p
    ctx.status = f"Holding {', '.join(entries) or 'nothing'}. Buying stretches below the lower band."
    return acts


def dip_buyer(ctx: Ctx) -> list[Action]:
    if not ctx.market_open:
        ctx.status = f"Market closed. Holding {', '.join(ctx.held_symbols()) or 'nothing'}."
        return []
    acts: list[Action] = []
    pos: dict[str, list[float | str]] = ctx.state.setdefault("pos", {})
    today = ctx.now.date()
    for sym in list(pos):
        p = ctx.price(sym)
        if p is None:
            continue
        if not ctx.held(sym, 50):
            pos.pop(sym)
            continue
        entry, day = float(pos[sym][0]), datetime.fromisoformat(str(pos[sym][1])).date()
        gain = p / entry - 1
        if gain >= 0.04:
            acts += sell_all(ctx, sym, f"Target hit: {pct(gain)}")
        elif gain <= -0.08:
            acts += sell_all(ctx, sym, f"Stop-loss: {pct(gain)}")
        elif (today - day).days >= 7:
            acts += sell_all(ctx, sym, f"Time stop after a week ({pct(gain)})")
        else:
            continue
        pos.pop(sym)
    drops = sorted((ctx.changes.get(s, 0.0), s) for s in SINGLE_STOCKS if s not in pos)
    for chg, sym in drops:
        if len(pos) >= 6 or chg > -3:
            break
        acts += buy(ctx, sym, min(0.12 * ctx.equity, ctx.cash), f"Down {chg:.1f}% today: buying the dip")
        pos[sym] = [ctx.price(sym) or 0.0, today.isoformat()]
    ctx.status = f"Holding {', '.join(pos) or 'nothing'}. Buying big stocks that drop 3% or more in a day."
    return acts


def contrarian(ctx: Ctx) -> list[Action]:
    day = period_key(ctx.now, "day")
    if ctx.state.get("day") == day:
        ctx.status = f"Holding yesterday's losers: {', '.join(ctx.held_symbols()) or 'none'}. Next swap tomorrow."
        return []
    moves = sorted((ctx.changes[s], s) for s in ALL_CRYPTO if s in ctx.changes)
    if len(moves) < 5:
        ctx.status = "Waiting for prices."
        return []
    losers = [s for _, s in moves[:3]]
    ctx.state["day"] = day
    ctx.status = "Today's picks, the 3 biggest 24h losers: " + ", ".join(f"{s} {c:+.1f}%" for c, s in moves[:3])
    acts: list[Action] = []
    for s in ctx.held_symbols():
        if s not in losers:
            acts += sell_all(ctx, s, "Daily swap: no longer among the biggest losers")
    return acts + rebalance(ctx, {s: 0.32 for s in losers}, "Short-term reversal: buy the 24h losers", 0.02, ())


GRID_COINS = ("BTC", "ETH")
GRID_STEP = 0.015


def grid_weaver(ctx: Ctx) -> list[Action]:
    acts: list[Action] = [Action("cancel", o["symbol"], order_id=int(o["id"])) for o in ctx.open_orders]
    # Cash and coins held by the orders we just cancelled are free again for the new grid.
    cash = ctx.cash + sum(float(o["reserved"]) for o in ctx.open_orders if o["side"] == "buy")
    centers: dict[str, float] = ctx.state.setdefault("centers", {})
    lot_usd = ctx.equity * 0.45 / 8
    notes = []
    for sym in GRID_COINS:
        p = ctx.price(sym)
        if p is None:
            continue
        held = float(ctx.positions.get(sym, Decimal(0))) + sum(
            float(o["qty"]) for o in ctx.open_orders if o["side"] == "sell" and o["symbol"] == sym
        )
        c = centers.get(sym, p)
        if not (c * (1 - GRID_STEP) ** 8 < p < c * (1 + GRID_STEP) ** 8):
            c = p  # price left the grid: re-centre it
        centers[sym] = c
        levels = [c * (1 + GRID_STEP) ** k for k in range(-8, 9)]
        below = [x for x in levels if x < p * 0.999][-3:]
        above = [x for x in levels if x > p * 1.001][:3]
        for lv in reversed(below):
            if cash < lot_usd * 1.01:
                break
            q = Decimal(str(round(lot_usd / lv, 8)))
            acts.append(Action("limit_buy", sym, qty=q, price=round(lv, 2), reason="Grid buy level"))
            cash -= lot_usd * 1.001
        for lv in above:
            sq = int(min(held, lot_usd / lv) * 1e8) / 1e8  # round down: never more than we hold
            if sq * lv < 10:
                break
            acts.append(Action("limit_sell", sym, qty=Decimal(str(sq)), price=round(lv, 2), reason="Grid sell level"))
            held -= sq
        notes.append(f"{sym} grid around {c:,.0f}")
    ctx.status = f"{'; '.join(notes)}. Buy orders every 1.5% below the price, sells every 1.5% above."
    return acts


# --- risk-based ----------------------------------------------------------------------------------------

RP = ("SPY", "QQQ", "IWM", "GLD", "BTC", "ETH")


def risk_parity(ctx: Ctx) -> list[Action]:
    month = period_key(ctx.now, "month")
    if ctx.state.get("month") == month:
        ctx.status = "Rebalanced this month. Weights are inverse to each asset's volatility."
        return []
    inv = {s: 1 / v for s in RP if (v := _vol(ctx, s)) is not None and v > 0}
    if len(inv) < len(RP):
        ctx.status = "Waiting for price history of every asset."
        return []
    if not ctx.market_open:
        ctx.status = "Monthly rebalance is due; waiting for the US market to open."
        return []
    total = sum(inv.values())
    w = {s: 0.98 * x / total for s, x in inv.items()}
    ctx.state["month"] = month
    ctx.status = "New weights: " + ", ".join(f"{s} {x * 100:.0f}%" for s, x in w.items())
    return rebalance(ctx, w, "Monthly risk-parity rebalance", 0.01, RP)


def vol_target(ctx: Ctx) -> list[Action]:
    w, notes = {}, []
    for sym in ("SPY", "BTC"):
        v = _vol(ctx, sym, 20)
        if v is None or v <= 0:
            continue
        w[sym] = 0.5 * min(1.0, 0.15 / v)
        notes.append(f"{sym} vol {v * 100:.0f}% → {w[sym] * 100:.0f}%")
    if not w:
        ctx.status = "Waiting for price history."
        return []
    ctx.status = "Targeting 15% volatility per half: " + "; ".join(notes) + ". The rest stays in cash."
    return rebalance(ctx, w, "Volatility targeting", 0.03, tuple(w))


# --- sentiment -----------------------------------------------------------------------------------------


def fear_greed(ctx: Ctx) -> list[Action]:
    if ctx.fear_greed is None:
        ctx.status = "Waiting for the Fear & Greed Index."
        return []
    value, label = ctx.fear_greed
    day = period_key(ctx.now, "day")
    if ctx.state.get("day") == day:
        ctx.status = f"Fear & Greed is {value} ({label}). Already acted today."
        return []
    if value <= 25 and ctx.cash > 1000:
        ctx.state["day"] = day
        ctx.status = f"Fear & Greed is {value} ({label}): others are fearful, so I'm buying."
        usd = ctx.cash * 0.20
        return buy(ctx, "BTC", usd * 0.6, f"Extreme fear ({value}): buy") + buy(
            ctx, "ETH", usd * 0.4, f"Extreme fear ({value}): buy"
        )
    if value >= 75 and ctx.held_symbols():
        ctx.state["day"] = day
        ctx.status = f"Fear & Greed is {value} ({label}): others are greedy, so I'm selling a quarter."
        acts: list[Action] = []
        for s in ctx.held_symbols():
            q = (ctx.positions[s] / 4).quantize(Decimal("0.00000001"))
            if q > 0:
                acts.append(Action("sell", s, qty=q, reason=f"Extreme greed ({value}): take a quarter off"))
        return acts
    ctx.status = f"Fear & Greed is {value} ({label}). Buy at 25 or below, sell at 75 or above."
    return []


FABER = ("SPY", "VTI", "QQQ", "IWM", "GLD")


def faber_timer(ctx: Ctx) -> list[Action]:
    month = period_key(ctx.now, "month")
    if ctx.state.get("month") == month:
        ctx.status = f"This month: holding {', '.join(ctx.state.get('in', [])) or 'cash'}. Next check on the 1st."
        return []
    on, known = [], []
    for sym in FABER:
        cl = ctx.closes(sym, "1d")
        m = sma(cl, 210)  # ~10 months of trading days
        if m is None:
            continue
        known.append(sym)
        if cl[-1] > m:
            on.append(sym)
    if len(known) < len(FABER):
        ctx.status = "Waiting for 10 months of daily stock history."
        return []
    if not ctx.market_open:
        ctx.status = "Monthly check is due; waiting for the US market to open."
        return []
    ctx.state.update(month=month, **{"in": on})
    ctx.status = f"Above their 10-month average: {', '.join(on) or 'none'}. Each gets 1/5; the rest is cash."
    return rebalance(ctx, {s: 0.195 for s in on}, "Monthly 10-month moving-average check", 0.01, FABER)


# --- the hamster ---------------------------------------------------------------------------------------

NAPS = ("Napping in the bedding.", "Stuffing cheeks with sunflower seeds.", "Running on the wheel. No trades.")


def hamster(ctx: Ctx, rng: random.Random | None = None) -> list[Action]:
    rng = rng or random.Random()  # noqa: S311 (a hamster, not cryptography)
    if rng.random() < 0.4:
        ctx.status = rng.choice(NAPS)
        return []
    choices = [s for s in ctx.prices if ctx.tradable(s)]
    if not choices:
        ctx.status = "Every tunnel is closed. Napping."
        return []
    sym = rng.choice(choices)
    if ctx.held(sym, 20):
        frac = rng.uniform(0.3, 1.0)
        q = (ctx.positions[sym] * Decimal(str(round(frac, 3)))).quantize(Decimal("0.00000001"))
        ctx.status = f"Ran into the {sym} tunnel and came out selling {frac * 100:.0f}% of it."
        return [Action("sell", sym, qty=q, reason="The wheel said sell")] if q > 0 else []
    usd = ctx.cash * rng.uniform(0.03, 0.15)
    ctx.status = f"Picked {sym} from the seed bowl. Buying ${usd:,.0f} of it."
    return buy(ctx, sym, usd, "The wheel said buy")


# --- roster --------------------------------------------------------------------------------------------

BOTS: tuple[BotSpec, ...] = (
    BotSpec(
        "index-monk",
        "Index Monk",
        "🧘",
        "#64748b",
        "Passive",
        "Buys the S&P 500 once and never touches it again.",
        ("Put all the cash into VOO (Vanguard S&P 500 ETF).", "Never sell. Never rebalance. Never panic."),
        "Most active fund managers trail the index after costs over 10-15 years (S&P SPIVA scorecards). "
        "This bot is the benchmark everyone else has to beat.",
        "Takes the full drawdown of the US stock market (−34% in 2020, −55% in 2008).",
        "S&P Dow Jones Indices, SPIVA U.S. Scorecard; Bogle, The Little Book of Common Sense Investing (2007).",
        ("VOO",),
        (),
        3600,
        index_monk,
    ),
    BotSpec(
        "diamond-hands",
        "Diamond Hands",
        "💎",
        "#06b6d4",
        "Passive",
        "60% Bitcoin, 40% Ether, held through every crash.",
        ("Buy 60% BTC and 40% ETH on day one.", "Hold forever. No stops, no rebalancing."),
        "Over most multi-year windows, simply holding the two largest coins has beaten actively traded "
        "crypto strategies once fees are counted. The crypto benchmark.",
        "Crypto drawdowns of 70-80% have happened several times (2018, 2022).",
        "Benchmark strategy; see Liu & Tsyvinski, Risks and Returns of Cryptocurrency (2021).",
        ("BTC", "ETH"),
        (),
        3600,
        diamond_hands,
    ),
    BotSpec(
        "steady-stacker",
        "Steady Stacker",
        "📅",
        "#f59e0b",
        "Passive",
        "Buys $1,000 of Bitcoin every day, no matter what.",
        ("Every day, buy $1,000 of BTC.", "Stop when the cash runs out (about 100 days)."),
        "Dollar-cost averaging removes the timing decision and buys more coins when prices are low. "
        "It usually trails a lump sum in rising markets but hurts less if you start at a peak.",
        "Keeps buying all the way down in a long bear market.",
        "Vanguard research, Dollar-cost averaging just means taking risk later (2012).",
        ("BTC",),
        (),
        3600,
        steady_stacker,
    ),
    BotSpec(
        "rebalancer",
        "The Rebalancer",
        "⚖️",
        "#8b5cf6",
        "Passive",
        "Fixed 40/20/20/20 mix of stocks, tech, gold and Bitcoin, rebalanced on drift.",
        (
            "Targets: 40% VTI, 20% QQQ, 20% GLD, 20% BTC.",
            "When any weight drifts more than 5 points from target, trade everything back to target.",
        ),
        "Rebalancing across assets that don't move together sells what rose and buys what fell, which "
        "can add a small 'rebalancing bonus' and keeps risk steady.",
        "In a strong one-way trend it keeps selling the winner too early.",
        "Bernstein, The Rebalancing Bonus (1996); Dalio, All Weather portfolio ideas.",
        tuple(REBALANCER_W),
        ("1d",),
        3600,
        rebalancer,
    ),
    BotSpec(
        "turtle",
        "The Turtle",
        "🐢",
        "#16a34a",
        "Trend",
        "The 1980s Turtle Traders' breakout system on six big coins.",
        (
            "Buy when a coin closes above its 20-day high.",
            "Sell when it closes below its 10-day low.",
            "Position size: risk 1% of equity per 1 ATR (average true range), max 20% per coin.",
        ),
        "Breakout systems catch the big trends that make most of the money, and cut losers quickly. "
        "Trend following has been profitable across asset classes for over a century.",
        "Many small losses in sideways markets (whipsaws) before a big trend pays for them.",
        "Faith, Way of the Turtle (2007); Hurst, Ooi & Pedersen, A Century of Evidence on Trend-Following (2017).",
        TURTLE_COINS,
        ("1d",),
        3600,
        turtle,
    ),
    BotSpec(
        "golden-cross",
        "Golden Cross",
        "✨",
        "#eab308",
        "Trend",
        "Holds a coin only while its 50-day average is above its 200-day average.",
        (
            "For BTC, ETH, SOL, BNB and XRP: hold ~20% when the 50-day SMA is above the 200-day SMA.",
            "Sell it when the 50-day falls below (a 'death cross').",
        ),
        "Moving-average rules have historically kept investors out of the worst of long crypto bear markets "
        "while staying in for most of the bull runs.",
        "Slow to react: it buys after a rally has started and sells after a fall is well under way.",
        "Corbet et al., The effectiveness of technical trading rules in cryptocurrency markets (2019).",
        GC_COINS,
        ("1d",),
        3600,
        golden_cross,
    ),
    BotSpec(
        "momentum-rotator",
        "Momentum Rotator",
        "🚀",
        "#ef4444",
        "Momentum",
        "Every week, holds the three coins that rose most over the last 30 days.",
        (
            "Each Monday, rank all 16 coins by 30-day return.",
            "Hold the top 3 (one third each), but only coins with a positive return; otherwise cash.",
        ),
        "Cross-sectional momentum (winners keep winning for a while) is one of the most documented "
        "effects in finance, and studies find it in crypto too.",
        "Momentum crashes: sharp reversals when the leaders suddenly turn.",
        "Jegadeesh & Titman (1993); Liu, Tsyvinski & Wu, Common Risk Factors in Cryptocurrency (2022).",
        ALL_CRYPTO,
        ("1d",),
        3600,
        momentum_rotator,
    ),
    BotSpec(
        "dual-momentum",
        "Dual Momentum",
        "🥊",
        "#f97316",
        "Momentum",
        "Each month, holds whichever of SPY, QQQ or IWM has the best year, or gold if none is up.",
        (
            "On the first trading day of each month, compare 12-month returns of SPY, QQQ and IWM.",
            "Hold the best one if its return is positive (absolute momentum); otherwise hold GLD.",
        ),
        "Combining relative momentum (pick the strongest) with absolute momentum (only if it's rising) "
        "has historically cut drawdowns sharply versus buy and hold.",
        "One decision a month: it can be caught by a fast crash mid-month.",
        "Antonacci, Dual Momentum Investing (2014).",
        ("SPY", "QQQ", "IWM", "GLD"),
        ("1d",),
        3600,
        dual_momentum,
    ),
    BotSpec(
        "trend-surfer",
        "Trend Surfer",
        "🌊",
        "#0ea5e9",
        "Trend",
        "Time-series momentum across stocks, gold and crypto, sized by volatility.",
        (
            "For SPY, QQQ, GLD, BTC and ETH: long if the 6-month return is positive, otherwise out.",
            "Size each position to about 10% annual volatility (so calm assets get more, wild ones less).",
        ),
        "Time-series momentum was profitable in almost every futures market studied since 1985, and "
        "volatility scaling makes the risk of each bet similar.",
        "Turning points: it stays long into the first part of a reversal.",
        "Moskowitz, Ooi & Pedersen, Time Series Momentum (2012).",
        TSMOM,
        ("1d",),
        3600,
        trend_surfer,
    ),
    BotSpec(
        "macd-crosser",
        "MACD Crosser",
        "📡",
        "#14b8a6",
        "Trend",
        "Trades MACD crossovers on 4-hour crypto charts.",
        (
            "For BTC, ETH, SOL, XRP and ADA on 4h candles: buy ~19% when MACD(12,26,9) crosses above its signal.",
            "Sell when it crosses back below.",
        ),
        "A faster trend signal that reacts within hours instead of weeks; studies of crypto find simple "
        "trend indicators carry some predictive power.",
        "Fast signals mean many trades, so fees and whipsaws add up.",
        "Appel, Technical Analysis: Power Tools for Active Investors (2005).",
        MACD_COINS,
        ("4h",),
        1800,
        macd_crosser,
    ),
    BotSpec(
        "breakout-hunter",
        "Breakout Hunter",
        "🏔️",
        "#a855f7",
        "Trend",
        "Buys coins making new 7-day highs and protects them with a trailing stop.",
        (
            "Buy 15% when a coin trades above its highest price of the last 7 days (hourly candles).",
            "Sell if it falls 8% below the highest price since buying. Max 5 positions.",
        ),
        "New highs attract attention and flows; a trailing stop lets winners run while capping losses.",
        "False breakouts that reverse straight away hit the stop.",
        "George & Hwang, The 52-Week High and Momentum Investing (2004), adapted to crypto.",
        ALL_CRYPTO,
        ("1h",),
        900,
        breakout_hunter,
    ),
    BotSpec(
        "rsi-sniper",
        "RSI Sniper",
        "🎯",
        "#dc2626",
        "Mean reversion",
        "Buys short, sharp dips in index ETFs that are in a long-term uptrend.",
        (
            "For SPY, QQQ, IWM and DIA: buy ~24% when RSI(2) is below 10 and the price is above the 200-day SMA.",
            "Sell when the price closes above its 5-day SMA.",
        ),
        "Stock indexes have tended to bounce after a few days of selling, as long as the long-term trend "
        "is up. A classic short-term edge with high win rates.",
        "Rare but large losses when a dip turns into a crash.",
        "Connors & Alvarez, Short Term Trading Strategies That Work (2008).",
        RSI2_ETFS,
        ("1d",),
        1800,
        rsi_sniper,
    ),
    BotSpec(
        "band-bouncer",
        "Band Bouncer",
        "🎈",
        "#ec4899",
        "Mean reversion",
        "Buys crypto stretched below the lower Bollinger band and sells at the middle.",
        (
            "For BTC, ETH, SOL, BNB, XRP and DOGE on 1h candles: buy 15% below the lower band (20, 2σ).",
            "Sell at the middle band, or cut the loss 6% below entry.",
        ),
        "Over hours, prices often snap back after an unusually large move away from their average.",
        "In a real crash the price keeps 'walking down' the lower band.",
        "Bollinger, Bollinger on Bollinger Bands (2001).",
        BB_COINS,
        ("1h",),
        900,
        band_bouncer,
    ),
    BotSpec(
        "dip-buyer",
        "Dip Buyer",
        "🛒",
        "#22c55e",
        "Mean reversion",
        "Buys big US stocks after a 3% one-day drop.",
        (
            "During market hours, buy 12% of a stock that is down 3% or more from yesterday's close.",
            "Sell at +4%, at −8%, or after a week. Max 6 positions.",
        ),
        "Large single-day drops in big, liquid stocks without big news tend to partly reverse.",
        "Some drops are the start of a bigger repricing (earnings misses, guidance cuts).",
        "Lehmann, Fads, Martingales, and Market Efficiency (1990) on short-term reversal.",
        SINGLE_STOCKS,
        (),
        900,
        dip_buyer,
    ),
    BotSpec(
        "contrarian",
        "The Contrarian",
        "🔄",
        "#6366f1",
        "Mean reversion",
        "Every day, buys the three coins that fell the most in 24 hours.",
        (
            "Once a day, rank all coins by 24-hour change.",
            "Swap the portfolio into the 3 biggest losers (about a third each).",
        ),
        "Short-term reversal: overreactions over a day are partly corrected over the next.",
        "Fights strong trends; a coin falling for a reason keeps falling.",
        "Jegadeesh, Evidence of Predictable Behavior of Security Returns (1990).",
        ALL_CRYPTO,
        (),
        3600,
        contrarian,
    ),
    BotSpec(
        "grid-weaver",
        "Grid Weaver",
        "🕸️",
        "#0891b2",
        "Market making",
        "Spreads limit orders every 1.5% above and below the price of BTC and ETH.",
        (
            "Keep 3 buy orders at 1.5% steps below the price and 3 sell orders above, for BTC and ETH.",
            "Each fill earns the 1.5% step when the price swings back. Re-centre when the price leaves the grid.",
        ),
        "In choppy, range-bound markets a grid harvests volatility, like a small market maker.",
        "In a strong trend it ends up all cash (rally) or holding falling coins (crash).",
        "Common exchange grid-bot design; see Binance Academy, What is grid trading.",
        GRID_COINS,
        (),
        900,
        grid_weaver,
    ),
    BotSpec(
        "risk-parity",
        "Risk Parity",
        "🛡️",
        "#2563eb",
        "Risk-based",
        "Weights six assets so each contributes the same risk.",
        (
            "Monthly, weight SPY, QQQ, IWM, GLD, BTC and ETH in inverse proportion to their 60-day volatility.",
            "Calm assets get big weights, volatile ones small.",
        ),
        "Balancing risk instead of dollars avoids one asset dominating the outcome; risk-parity funds "
        "have had better risk-adjusted returns than 60/40 over long periods.",
        "When correlations jump in a crisis, everything falls together.",
        "Asness, Frazzini & Pedersen, Leverage Aversion and Risk Parity (2012).",
        RP,
        ("1d",),
        3600,
        risk_parity,
    ),
    BotSpec(
        "vol-target",
        "Vol Target",
        "🎚️",
        "#7c3aed",
        "Risk-based",
        "Half S&P 500, half Bitcoin, each scaled down when markets get wild.",
        (
            "Target 15% annual volatility for each half: weight = 50% × min(1, 15% / 20-day volatility).",
            "Rebalance when a weight is 3 points off; the rest stays in cash.",
        ),
        "Volatility clusters: calm periods follow calm ones. Cutting exposure when volatility is high has "
        "improved risk-adjusted returns in several studies.",
        "Often under-invested in bull markets, especially in Bitcoin.",
        "Moreira & Muir, Volatility-Managed Portfolios (2017).",
        ("SPY", "BTC"),
        ("1d",),
        3600,
        vol_target,
    ),
    BotSpec(
        "fear-greed",
        "Fear & Greed",
        "😱",
        "#b45309",
        "Sentiment",
        "Buys crypto on extreme fear and trims on extreme greed.",
        (
            "Read the Crypto Fear & Greed Index (alternative.me) once a day.",
            "25 or below: put 20% of cash into BTC/ETH. 75 or above: sell a quarter of holdings.",
        ),
        "'Be fearful when others are greedy.' Sentiment extremes have often marked turning points.",
        "Fear can stay extreme for weeks while prices keep falling.",
        "Baker & Wurgler, Investor Sentiment in the Stock Market (2007); alternative.me index.",
        ("BTC", "ETH"),
        (),
        3600,
        fear_greed,
    ),
    BotSpec(
        "faber-timer",
        "Faber Timer",
        "📈",
        "#0d9488",
        "Trend",
        "Holds each of five ETFs only while it's above its 10-month average.",
        (
            "Monthly, for SPY, VTI, QQQ, IWM and GLD: hold a 1/5 slice if the price is above its 210-day SMA.",
            "Otherwise that slice goes to cash.",
        ),
        "A simple monthly timing rule that historically kept returns close to buy and hold with much "
        "smaller drawdowns.",
        "Lags at turning points; can sit in cash during a sharp V-shaped recovery.",
        "Faber, A Quantitative Approach to Tactical Asset Allocation (2007).",
        FABER,
        ("1d",),
        3600,
        faber_timer,
    ),
    BotSpec(
        "hamster",
        "Peanut the Hamster",
        "🐹",
        "#d97706",
        "Chaos",
        "Picks assets at random from the seed bowl. A random-walk control group with whiskers.",
        (
            "Every hour: 40% chance of a nap.",
            "Otherwise pick a random asset. If he owns it, sell 30-100% of it; if not, buy 3-15% of his cash.",
        ),
        "Pet hamsters, octopuses and dart-throwing monkeys have famously kept up with professionals. "
        "Peanut shows how much of the leaderboard is luck.",
        "Pure randomness, and he pays a fee on every trade.",
        "Malkiel, A Random Walk Down Wall Street (1973).",
        (),
        (),
        3600,
        hamster,
    ),
)

BY_KEY = {b.key: b for b in BOTS}
assert len(BY_KEY) == len(BOTS) == 21
assert all(" " in b.name for b in BOTS)
