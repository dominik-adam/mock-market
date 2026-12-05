from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path

from mock_market.assets import ASSETS, us_market_open
from mock_market.db import Database
from mock_market.feeds.binance import parse_mini_ticker
from mock_market.feeds.finnhub import parse_trades
from mock_market.pricehub import PriceHub


def test_parse_binance_mini_ticker() -> None:
    msg = {
        "stream": "btcusdt@miniTicker",
        "data": {"e": "24hrMiniTicker", "E": 1700000000000, "s": "BTCUSDT", "c": "43000.10", "o": "42000.00"},
    }
    assert parse_mini_ticker(msg) == ("BTC", D("43000.10"), 1700000000.0, D("42000.00"))
    assert parse_mini_ticker({"data": {"s": "BTCEUR", "c": "1", "o": "1"}}) is None


def test_parse_finnhub_keeps_last_trade_per_symbol() -> None:
    msg = {
        "type": "trade",
        "data": [
            {"s": "AAPL", "p": 190.1, "t": 1000, "v": 1},
            {"s": "AAPL", "p": 190.3, "t": 3000, "v": 1},
            {"s": "AAPL", "p": 190.2, "t": 2000, "v": 1},
            {"s": "MSFT", "p": 400, "t": 1000, "v": 1},
            {"bad": 1},
        ],
    }
    assert parse_trades(msg) == {"AAPL": (D("190.3"), 3.0), "MSFT": (D("400"), 1.0)}
    assert parse_trades({"type": "ping"}) == {}


def test_universe_fits_finnhub_free_limit() -> None:
    assert sum(a.kind == "stock" for a in ASSETS) <= 50


def test_market_hours() -> None:
    assert us_market_open(datetime(2026, 12, 7, 15, 0, tzinfo=UTC))  # Monday 10:00 New York
    assert not us_market_open(datetime(2026, 12, 7, 14, 0, tzinfo=UTC))  # 09:00 New York
    assert not us_market_open(datetime(2026, 12, 5, 16, 0, tzinfo=UTC))  # Saturday


def test_hub_ignores_stale_and_unknown() -> None:
    h = PriceHub()
    h.update("BTC", D("100"), 10.0)
    h.update("BTC", D("90"), 5.0, ref=D("80"))
    assert h.price("BTC") == D("100") and h.quotes["BTC"].ref == D("80")
    h.update("NOPE", D("1"), 11.0)
    h.update("ETH", D("-1"), 11.0)
    assert set(h.quotes) == {"BTC"}


def test_hub_broadcasts_changes_and_reports_live_prices() -> None:
    async def run() -> None:
        h = PriceHub()
        q = h.subscribe()
        seen: list[dict[str, D]] = []

        async def on_live(p: dict[str, D]) -> None:
            seen.append(p)

        h.update("BTC", D("100"), 10.0)
        h.update("AAPL", D("200"), 10.0, live=False)
        await h.tick(on_live)
        msg = q.get_nowait()
        assert msg.startswith("event: prices") and '"BTC"' in msg and '"AAPL"' in msg
        assert seen == [{"BTC": D("100")}]  # a closed-market quote can't fill limit orders
        await h.tick(on_live)
        assert q.empty()

    asyncio.run(run())


def test_stock_ticks_become_minute_bars(tmp_path: Path) -> None:
    clock = [120.0]
    h = PriceHub(Database(tmp_path / "x.db"), clock=lambda: clock[0])
    for t, p in [(60, "10"), (70, "12"), (80, "9"), (119, "11"), (125, "13")]:
        h.update("AAPL", D(p), float(t))
    h.flush_bars()
    assert h.bars("AAPL", 0) == [(60, 10.0, 12.0, 9.0, 11.0), (120, 13.0, 13.0, 13.0, 13.0)]
    h2 = PriceHub(h.db)
    h2.seed_from_db()
    assert h2.price("AAPL") == D("11")


def test_parse_fx_rates() -> None:
    from mock_market.fx import parse_rates

    body = {"base": "USD", "date": "2026-12-04", "rates": {"EUR": 0.92584, "CZK": 22.589, "XXX": 1, "GBP": -1}}
    assert parse_rates(body) == ("2026-12-04", {"EUR": 0.92584, "CZK": 22.589})
    try:
        parse_rates({"base": "EUR", "rates": {}})
    except ValueError:
        pass
    else:
        raise AssertionError("non-USD base accepted")


def test_universe_has_xlm_and_etfs() -> None:
    from mock_market.assets import BY_SYMBOL

    assert BY_SYMBOL["XLM"].kind == "crypto"
    assert all(BY_SYMBOL[s].etf and BY_SYMBOL[s].kind == "stock" for s in ["SPY", "VOO", "QQQ"])
