"""The tradable universe: a fixed, curated list (Finnhub's free WebSocket allows 50 symbols)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

Kind = Literal["stock", "crypto"]


@dataclass(frozen=True)
class Asset:
    symbol: str
    name: str
    kind: Kind

    @property
    def upstream(self) -> str:
        """Symbol at the data source: Binance USDT pair for crypto, the ticker for stocks."""
        return f"{self.symbol}USDT" if self.kind == "crypto" else self.symbol


_STOCKS = [
    ("AAPL", "Apple"),
    ("MSFT", "Microsoft"),
    ("NVDA", "NVIDIA"),
    ("AMZN", "Amazon"),
    ("GOOGL", "Alphabet"),
    ("META", "Meta Platforms"),
    ("TSLA", "Tesla"),
    ("AVGO", "Broadcom"),
    ("AMD", "AMD"),
    ("NFLX", "Netflix"),
    ("PLTR", "Palantir"),
    ("UBER", "Uber"),
    ("INTC", "Intel"),
    ("JPM", "JPMorgan Chase"),
    ("V", "Visa"),
    ("MA", "Mastercard"),
    ("WMT", "Walmart"),
    ("COST", "Costco"),
    ("KO", "Coca-Cola"),
    ("PEP", "PepsiCo"),
    ("MCD", "McDonald's"),
    ("NKE", "Nike"),
    ("DIS", "Disney"),
    ("SPY", "S&P 500 ETF"),
    ("QQQ", "Nasdaq-100 ETF"),
]

_CRYPTO = [
    ("BTC", "Bitcoin"),
    ("ETH", "Ethereum"),
    ("SOL", "Solana"),
    ("BNB", "BNB"),
    ("XRP", "XRP"),
    ("ADA", "Cardano"),
    ("DOGE", "Dogecoin"),
    ("AVAX", "Avalanche"),
    ("DOT", "Polkadot"),
    ("LINK", "Chainlink"),
    ("LTC", "Litecoin"),
    ("TRX", "TRON"),
    ("NEAR", "NEAR Protocol"),
    ("UNI", "Uniswap"),
    ("SHIB", "Shiba Inu"),
]

ASSETS: tuple[Asset, ...] = tuple(
    [Asset(s, n, "crypto") for s, n in _CRYPTO] + [Asset(s, n, "stock") for s, n in _STOCKS]
)
BY_SYMBOL: dict[str, Asset] = {a.symbol: a for a in ASSETS}
CRYPTO = tuple(a for a in ASSETS if a.kind == "crypto")
STOCKS = tuple(a for a in ASSETS if a.kind == "stock")

assert len(BY_SYMBOL) == len(ASSETS), "duplicate symbol"

NEW_YORK = ZoneInfo("America/New_York")


def us_market_open(now: datetime) -> bool:
    """Regular NYSE session, Mon-Fri 09:30-16:00 New York time. Exchange holidays are not modelled."""
    ny = now.astimezone(NEW_YORK)
    return ny.weekday() < 5 and time(9, 30) <= ny.time() < time(16, 0)


def is_open(asset: Asset, now: datetime) -> bool:
    return True if asset.kind == "crypto" else us_market_open(now)
