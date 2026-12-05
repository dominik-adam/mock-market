from __future__ import annotations

import math
import random
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mock_market.assets import ASSETS
from mock_market.bots.base import Action, Ctx, rebalance
from mock_market.bots.engine import BotEngine
from mock_market.bots.strategies import BOTS, BY_KEY, hamster
from mock_market.db import Database
from mock_market.indicators import Candle, atr, bollinger, donchian, macd, ret, rsi, sma, volatility
from mock_market.marketdata import MarketData, parse_tiingo
from mock_market.pricehub import PriceHub
from mock_market.trading import Trader

D = Decimal
OPEN = datetime(2026, 12, 2, 16, 0, tzinfo=UTC)  # a Wednesday, 11:00 in New York
CLOSED = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)  # a Saturday


# --- indicators -------------------------------------------------------------------------------------


def test_simple_indicators() -> None:
    xs = [float(x) for x in range(1, 11)]
    assert sma(xs, 4) == 8.5
    assert sma(xs, 11) is None
    assert ret(xs, 9) == pytest.approx(9.0)
    assert rsi(xs, 3) == 100.0  # only gains
    assert rsi([3.0, 2.0, 1.0, 0.5], 3) == 0.0  # only losses
    lo, mid, hi = bollinger([1.0, 2.0, 3.0, 4.0], 4, 2) or (0, 0, 0)
    assert mid == 2.5 and hi - mid == pytest.approx(2 * math.sqrt(1.25)) and mid - lo == hi - mid


def test_candle_indicators() -> None:
    cs: list[Candle] = [(i, 10.0, 11.0 + i, 9.0 - i * 0.1, 10.0) for i in range(30)]
    low, high = donchian(cs, 20) or (0, 0)
    assert high == 11.0 + 28 and low == pytest.approx(9.0 - 2.8)  # excludes the last candle
    a = atr(cs, 5)
    assert a is not None and a > 2


def test_macd_and_volatility() -> None:
    up = [100 * 1.01**i for i in range(60)]
    line, sig = macd(up) or (0, 0)
    assert line > 0 and line > sig * 0.99
    assert volatility([100.0] * 30, 20, 252) == 0.0
    v = volatility([100 * (1.01 if i % 2 else 0.99) ** (i % 2) for i in range(40)], 20, 252)
    assert v is not None and v > 0.1


# --- helpers ----------------------------------------------------------------------------------------


def synthetic(trend: float, n: int = 420, step: int = 86400, noise: float = 0.02, seed: int = 1) -> list[Candle]:
    rng = random.Random(seed)
    p, out, t0 = 100.0, [], int(OPEN.timestamp()) - n * step
    for i in range(n):
        o = p
        p = max(0.01, p * (1 + trend + rng.uniform(-noise, noise)))
        out.append((t0 + i * step, o, max(o, p) * 1.01, min(o, p) * 0.99, p))
    return out


def make_ctx(
    at: datetime = OPEN,
    trend: float = 0.002,
    cash: float = 100_000,
    positions: dict[str, Decimal] | None = None,
    history: bool = True,
    **kw: Any,
) -> Ctx:
    series = {a.symbol: synthetic(trend, seed=i) for i, a in enumerate(ASSETS)}
    hourly = {a.symbol: synthetic(trend / 24, step=3600, noise=0.005, seed=i) for i, a in enumerate(ASSETS)}

    def hist(sym: str, frame: str) -> list[Candle]:
        if not history:
            return []
        if frame == "1d":
            return series[sym]
        return hourly[sym][-200:]

    prices = {s: c[-1][4] for s, c in series.items()}
    return Ctx(
        now=at,
        market_open=at.weekday() < 5,
        cash=cash,
        equity=cash + sum(float(q) * prices[s] for s, q in (positions or {}).items()),
        positions=positions or {},
        open_orders=[],
        state={},
        prices=prices,
        changes={s: -5.0 if i % 3 == 0 else 1.0 for i, s in enumerate(prices)},
        history=hist,
        **kw,
    )


# --- strategies -------------------------------------------------------------------------------------


def test_roster_is_diverse() -> None:
    assert len(BOTS) == 21
    assert len({b.color for b in BOTS}) == 21 and len({b.emoji for b in BOTS}) == 21
    assert len({b.style for b in BOTS}) >= 7
    for b in BOTS:
        assert b.rules and b.why and b.risks and b.source and b.tagline


@pytest.mark.parametrize("spec", BOTS, ids=lambda b: b.key)
@pytest.mark.parametrize("scenario", ["uptrend", "downtrend", "no-history", "weekend"])
def test_every_strategy_decides(spec: Any, scenario: str) -> None:
    ctx = {
        "uptrend": lambda: make_ctx(trend=0.004, fear_greed=(15, "Extreme Fear")),
        "downtrend": lambda: make_ctx(trend=-0.004, fear_greed=(80, "Extreme Greed")),
        "no-history": lambda: make_ctx(history=False),
        "weekend": lambda: make_ctx(at=CLOSED),
    }[scenario]()
    actions = spec.decide(ctx)
    assert ctx.status, "every run explains itself"
    spent = sum(a.usd or 0 for a in actions if a.kind == "buy")
    assert spent <= ctx.cash * 1.01
    for a in actions:
        assert isinstance(a, Action)
        if a.symbol and a.kind != "cancel":
            assert ctx.tradable(a.symbol), f"{spec.key} traded {a.symbol} while its market is closed"
        if a.kind in ("buy", "limit_buy"):
            assert a.reason


def test_trend_followers_buy_uptrends_and_skip_downtrends() -> None:
    for key in ("golden-cross", "trend-surfer", "faber-timer"):
        assert any(a.kind == "buy" for a in BY_KEY[key].decide(make_ctx(trend=0.004))), key
        assert not any(a.kind == "buy" for a in BY_KEY[key].decide(make_ctx(trend=-0.004))), key


def test_dca_buys_once_a_day() -> None:
    ctx = make_ctx()
    assert [a.usd for a in BY_KEY["steady-stacker"].decide(ctx)] == [1000]
    assert BY_KEY["steady-stacker"].decide(ctx) == []  # same day, same state


def test_rebalance_sells_before_buying() -> None:
    ctx = make_ctx(cash=0, positions={"BTC": D(1)})
    btc = ctx.prices["BTC"]
    acts = rebalance(ctx, {"ETH": 0.5}, "test")
    assert [a.kind for a in acts] == ["sell", "buy"]
    assert acts[0].symbol == "BTC" and acts[0].qty == D(1)
    assert acts[1].usd == pytest.approx(btc / 2)


def test_hamster_is_random_but_reproducible() -> None:
    a = [hamster(make_ctx(), random.Random(7)) for _ in range(3)]
    assert a[0] == a[1] == a[2]
    outcomes = {len(hamster(make_ctx(), random.Random(s))) for s in range(30)}
    assert outcomes == {0, 1}  # sometimes naps, sometimes trades one asset


def test_parse_tiingo_skips_bad_rows() -> None:
    rows: list[dict[str, Any]] = [
        {"date": "2026-12-01T00:00:00.000Z", "adjOpen": 1, "adjHigh": 2, "adjLow": 0.5, "adjClose": 1.5},
        {"date": "2026-12-02T00:00:00.000Z", "adjOpen": None},
    ]
    assert parse_tiingo(rows) == [("2026-12-01", 1.0, 2.0, 0.5, 1.5)]


# --- engine -----------------------------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> BotEngine:
    db = Database(tmp_path / "m.db", tmp_path / "s.db")
    hub = PriceHub()
    hub.update("BTC", D("50000"), 1000.0, ref=D("51000"))
    hub.update("ETH", D("2500"), 1000.0, ref=D("2400"))
    trader = Trader(db, hub.price, D("100000"), D("0.001"))
    e = BotEngine(db, trader, hub, MarketData(db))
    e.seed()
    return e


def test_seed_is_idempotent_and_bots_cannot_log_in(engine: BotEngine) -> None:
    ids = dict(engine.ids)
    assert len(ids) == 21 and engine.seed() == ids
    from mock_market.auth import Accounts, AuthError

    with pytest.raises(AuthError):
        Accounts(engine.db, D("100000")).login("Diamond Hands", "!bot")


def test_engine_runs_a_bot_end_to_end(engine: BotEngine) -> None:
    ctx = engine.run_once(BY_KEY["diamond-hands"], OPEN)
    assert "BTC" in ctx.status
    pf = engine.trader.portfolio(engine.ids["diamond-hands"])
    assert {p["symbol"] for p in pf["positions"]} == {"BTC", "ETH"}
    assert D(pf["available_cash"]) < 1000
    trades = engine.trader.trades(engine.ids["diamond-hands"])
    assert all(t["note"].startswith("HODL") for t in trades)
    assert not engine.due(BY_KEY["diamond-hands"], OPEN)


def test_engine_clamps_buys_and_survives_errors(engine: BotEngine) -> None:
    spec = BY_KEY["hamster"]
    done, errors = engine.execute(
        spec,
        [
            Action("buy", "BTC", usd=10_000_000, reason="too much"),
            Action("sell", "ETH", qty=D(5), reason="not held"),
            Action("buy", "AAPL", usd=100, reason="no price"),
        ],
    )
    assert done == 1 and len(errors) == 2
    assert D(engine.trader.portfolio(engine.ids["hamster"])["available_cash"]) < 500


def test_grid_places_and_replaces_orders(engine: BotEngine) -> None:
    spec = BY_KEY["grid-weaver"]
    engine.run_once(spec, OPEN)
    first = engine.trader.portfolio(engine.ids["grid-weaver"])["open_orders"]
    assert len(first) == 6 and all(o["side"] == "buy" for o in first)  # nothing held to sell yet
    engine.run_once(spec, OPEN)
    second = engine.trader.portfolio(engine.ids["grid-weaver"])["open_orders"]
    assert len(second) == 6 and {o["id"] for o in first}.isdisjoint(o["id"] for o in second)


# --- API --------------------------------------------------------------------------------------------


def test_bots_api_is_public(client: TestClient) -> None:
    bots = client.get("/api/bots").json()["bots"]
    assert len(bots) == 21 and bots[0]["return_pct"] == 0
    d = client.get("/api/bots/turtle").json()
    assert d["name"] == "The Turtle" and d["rules"] and d["portfolio"]["equity"] == "100000"
    assert client.get("/api/bots/nope").status_code == 404
    lb = client.get("/api/leaderboard").json()["leaders"]
    assert next(x for x in lb if x["username"] == "The Turtle")["bot"]["key"] == "turtle"
