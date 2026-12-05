"""Price history for the trading bots. See docs/decisions/0003.

- Crypto candles (1h, 4h, 1d): Binance public klines, cached in memory for a few minutes.
- Stock/ETF daily candles: Tiingo end-of-day prices (free key, ~50 requests/hour). Stored in SQLite so a
  restart never refetches, and topped up once per trading day, one request every 75 s.
- Crypto Fear & Greed Index: alternative.me, refreshed hourly.

Strategies only read from these caches (synchronously); the engine fills them before each run.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from .assets import BY_SYMBOL, NEW_YORK, STOCKS
from .db import Database
from .feeds.binance import REST_BASE as BINANCE_REST
from .indicators import Candle

log = logging.getLogger(__name__)

TIINGO = "https://api.tiingo.com/tiingo/daily"
FEAR_GREED = "https://api.alternative.me/fng/"

CRYPTO_FRAMES = {"1h": (200, 300), "4h": (200, 900), "1d": (400, 1800)}  # frame -> (limit, ttl seconds)
HISTORY_DAYS = 550  # enough for 200-day and 12-month (252 trading days) signals


def last_completed_session(now: datetime) -> date:
    """The most recent New York weekday whose regular session has closed (holidays not modelled)."""
    ny = now.astimezone(NEW_YORK)
    d = ny.date() if ny.hour >= 17 else ny.date() - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def parse_tiingo(rows: Iterable[dict[str, Any]]) -> list[tuple[str, float, float, float, float]]:
    out = []
    for r in rows:
        try:
            d = str(r["date"])[:10]
            o, h, lo, c = (float(r[k]) for k in ("adjOpen", "adjHigh", "adjLow", "adjClose"))
        except (KeyError, TypeError, ValueError):
            continue
        if min(o, h, lo, c) > 0:
            out.append((d, o, h, lo, c))
    return out


class MarketData:
    def __init__(self, db: Database, tiingo_key: str = "") -> None:
        self.db = db
        self.tiingo_key = tiingo_key
        self._crypto: dict[tuple[str, str], tuple[float, list[Candle]]] = {}
        self._daily: dict[str, list[Candle]] = {}
        self._lock = asyncio.Lock()
        self.fear_greed: tuple[int, str] | None = None
        self._fg_at = 0.0
        self.load_daily()

    # --- reads (sync, used by strategies) -------------------------------------------------------------
    def candles(self, symbol: str, frame: str) -> list[Candle]:
        asset = BY_SYMBOL.get(symbol)
        if asset is None:
            return []
        if asset.kind == "stock":
            return self._daily.get(symbol, []) if frame == "1d" else []
        hit = self._crypto.get((symbol, frame))
        return [] if hit is None else hit[1]

    def has_stock_history(self) -> bool:
        return any(len(v) >= 200 for v in self._daily.values())

    # --- crypto ---------------------------------------------------------------------------------------
    async def ensure(self, client: httpx.AsyncClient, symbols: Iterable[str], frames: Iterable[str]) -> None:
        """Fetch any stale crypto candles the caller needs."""
        frames = [f for f in frames if f in CRYPTO_FRAMES]
        async with self._lock:
            for sym in symbols:
                asset = BY_SYMBOL.get(sym)
                if asset is None or asset.kind != "crypto":
                    continue
                for frame in frames:
                    limit, ttl = CRYPTO_FRAMES[frame]
                    hit = self._crypto.get((sym, frame))
                    if hit is not None and time.monotonic() - hit[0] < ttl:
                        continue
                    try:
                        r = await client.get(
                            f"{BINANCE_REST}/klines",
                            params={"symbol": asset.upstream, "interval": frame, "limit": limit},
                        )
                        r.raise_for_status()
                        rows = [
                            (int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4])) for k in r.json()
                        ]
                        self._crypto[(sym, frame)] = (time.monotonic(), rows)
                    except httpx.HTTPError as e:
                        log.warning("klines %s %s: %s", sym, frame, type(e).__name__)

    # --- stocks (Tiingo) ------------------------------------------------------------------------------
    def load_daily(self) -> None:
        with self.db.read() as conn:
            rows = conn.execute("SELECT symbol, d, o, h, l, c FROM daily_bars ORDER BY symbol, d").fetchall()
        daily: dict[str, list[Candle]] = {}
        for r in rows:
            t = int(datetime.fromisoformat(r["d"]).replace(tzinfo=UTC).timestamp())
            daily.setdefault(r["symbol"], []).append((t, r["o"], r["h"], r["l"], r["c"]))
        self._daily = daily

    def _last_day(self, symbol: str) -> str | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT MAX(d) AS d FROM daily_bars WHERE symbol = ?", (symbol,)).fetchone()
        return None if row is None else row["d"]

    def store_daily(self, symbol: str, rows: list[tuple[str, float, float, float, float]]) -> None:
        with self.db.write() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO daily_bars(symbol, d, o, h, l, c) VALUES (?, ?, ?, ?, ?, ?)",
                [(symbol, *r) for r in rows],
            )
            cutoff = (date.today() - timedelta(days=HISTORY_DAYS + 30)).isoformat()
            conn.execute("DELETE FROM daily_bars WHERE symbol = ? AND d < ?", (symbol, cutoff))

    async def run_tiingo(self, client: httpx.AsyncClient, spacing_s: float = 75, check_every_s: float = 3600) -> None:
        if not self.tiingo_key:
            log.warning("TIINGO_API_KEY not set: stock bots wait for daily price history")
            return
        tried: dict[str, float] = {}
        while True:
            target = last_completed_session(datetime.now(UTC)).isoformat()
            for a in STOCKS:
                last = await asyncio.to_thread(self._last_day, a.symbol)
                if last is not None and last >= target:
                    continue
                if time.monotonic() - tried.get(a.symbol, -1e9) < 6 * 3600:
                    continue  # e.g. an exchange holiday: no new bar will appear today
                tried[a.symbol] = time.monotonic()
                start = (
                    (date.fromisoformat(last) - timedelta(days=5)).isoformat()
                    if last
                    else (date.today() - timedelta(days=HISTORY_DAYS)).isoformat()
                )
                try:
                    r = await client.get(
                        f"{TIINGO}/{a.upstream}/prices", params={"startDate": start, "token": self.tiingo_key}
                    )
                    r.raise_for_status()
                    rows = parse_tiingo(r.json())
                    await asyncio.to_thread(self.store_daily, a.symbol, rows)
                    await asyncio.to_thread(self.load_daily)
                    log.info("tiingo %s: %d bars from %s", a.symbol, len(rows), start)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # the token is a query parameter: never log the URL
                    status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
                    log.warning("tiingo %s: %s", a.symbol, status)
                await asyncio.sleep(spacing_s)
            await asyncio.sleep(check_every_s)

    # --- sentiment ------------------------------------------------------------------------------------
    async def refresh_fear_greed(self, client: httpx.AsyncClient) -> None:
        if self.fear_greed is not None and time.monotonic() - self._fg_at < 3600:
            return
        try:
            r = await client.get(FEAR_GREED, params={"limit": 1})
            r.raise_for_status()
            d = r.json()["data"][0]
            self.fear_greed = (int(d["value"]), str(d["value_classification"]))
            self._fg_at = time.monotonic()
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as e:
            log.warning("fear & greed: %s", type(e).__name__)
