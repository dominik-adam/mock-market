"""In-memory last prices, fanned out to browsers once a second.

The server holds the only upstream connections (Binance, Finnhub), so the number of visitors never
touches a third-party rate limit. Updates are coalesced: each browser gets at most one message per
second with only the symbols that changed. Stock ticks are also folded into 1-minute bars, because
Finnhub's free tier has no historical candles.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from .assets import BY_SYMBOL
from .db import Database
from .ledger import qstr

log = logging.getLogger(__name__)

BAR_KEEP_DAYS = 30


@dataclass
class Quote:
    symbol: str
    price: Decimal
    ref: Decimal | None  # 24 h open (crypto) or previous close (stocks), for the day change
    ts: float  # unix seconds of the last trade

    def to_json(self) -> dict[str, object]:
        change = None
        if self.ref is not None and self.ref > 0:
            change = float((self.price - self.ref) / self.ref * 100)
        return {
            "p": qstr(self.price),
            "ref": None if self.ref is None else qstr(self.ref),
            "chg": change,
            "ts": int(self.ts),
        }


OnLive = Callable[[dict[str, Decimal]], Awaitable[None]]


class PriceHub:
    def __init__(self, db: Database | None = None, clock: Callable[[], float] = time.time) -> None:
        self.db = db
        self.clock = clock
        self.quotes: dict[str, Quote] = {}
        self._dirty: set[str] = set()
        self._live_dirty: set[str] = set()
        self._bars: dict[str, list[float]] = {}  # symbol -> [t, o, h, l, c] of the current minute
        self._done_bars: list[tuple[str, int, float, float, float, float]] = []
        self._subs: set[asyncio.Queue[str]] = set()

    # --- updates from feeds -------------------------------------------------------------------
    def update(
        self,
        symbol: str,
        price: Decimal,
        ts: float | None = None,
        ref: Decimal | None = None,
        live: bool = True,
    ) -> None:
        """Record a price. ``live`` marks a real trade tick (it can fill limit orders); quote
        refreshes while the market is closed are not live."""
        if symbol not in BY_SYMBOL or not price.is_finite() or price <= 0:
            return
        t = self.clock() if ts is None else ts
        q = self.quotes.get(symbol)
        if q is None:
            self.quotes[symbol] = Quote(symbol, price, ref, t)
        else:
            if t < q.ts:  # out-of-order tick or a stale quote: keep the newer price
                if ref is not None and ref != q.ref:
                    q.ref = ref
                    self._dirty.add(symbol)
                return
            q.price, q.ts = price, t
            if ref is not None:
                q.ref = ref
        self._dirty.add(symbol)
        if live:
            self._live_dirty.add(symbol)
            if BY_SYMBOL[symbol].kind == "stock":
                self._add_to_bar(symbol, float(price), t)

    def set_ref(self, symbol: str, ref: Decimal) -> None:
        q = self.quotes.get(symbol)
        if q is not None and q.ref != ref:
            q.ref = ref
            self._dirty.add(symbol)

    def _add_to_bar(self, symbol: str, p: float, t: float) -> None:
        minute = int(t // 60 * 60)
        bar = self._bars.get(symbol)
        if bar is None or minute > bar[0]:
            if bar is not None:
                self._done_bars.append((symbol, int(bar[0]), bar[1], bar[2], bar[3], bar[4]))
            self._bars[symbol] = [minute, p, p, p, p]
        elif minute == bar[0]:
            bar[2], bar[3], bar[4] = max(bar[2], p), min(bar[3], p), p

    def price(self, symbol: str) -> Decimal | None:
        q = self.quotes.get(symbol)
        return None if q is None else q.price

    def snapshot(self) -> dict[str, dict[str, object]]:
        return {s: q.to_json() for s, q in self.quotes.items()}

    # --- bars -----------------------------------------------------------------------------------
    def seed_from_db(self) -> None:
        """After a restart, show the last recorded stock price until the feed sends a new one."""
        if self.db is None:
            return
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT b.symbol, b.c, b.t FROM bars b JOIN "
                "(SELECT symbol, MAX(t) AS t FROM bars GROUP BY symbol) m ON b.symbol = m.symbol AND b.t = m.t"
            ).fetchall()
        for r in rows:
            if r["symbol"] not in self.quotes:
                self.update(r["symbol"], Decimal(str(r["c"])), float(r["t"]) + 59, live=False)

    def flush_bars(self, include_open: bool = False) -> int:
        done, self._done_bars = self._done_bars, []
        if include_open:
            done += [(s, int(b[0]), b[1], b[2], b[3], b[4]) for s, b in self._bars.items()]
        if not done or self.db is None:
            return 0
        with self.db.write() as conn:
            conn.executemany(
                "INSERT INTO bars(symbol, t, o, h, l, c) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(symbol, t) DO UPDATE SET h = MAX(h, excluded.h), l = MIN(l, excluded.l), "
                "c = excluded.c",
                done,
            )
            conn.execute("DELETE FROM bars WHERE t < ?", (int(self.clock()) - BAR_KEEP_DAYS * 86400,))
        return len(done)

    def bars(self, symbol: str, since: int) -> list[tuple[int, float, float, float, float]]:
        out: list[tuple[int, float, float, float, float]] = []
        if self.db is not None:
            with self.db.read() as conn:
                out = [
                    (r["t"], r["o"], r["h"], r["l"], r["c"])
                    for r in conn.execute(
                        "SELECT t, o, h, l, c FROM bars WHERE symbol = ? AND t >= ? ORDER BY t",
                        (symbol, since),
                    )
                ]
        cur = self._bars.get(symbol)
        if cur is not None and cur[0] >= since:
            if out and out[-1][0] == int(cur[0]):
                out.pop()
            out.append((int(cur[0]), cur[1], cur[2], cur[3], cur[4]))
        return out

    # --- fan-out -------------------------------------------------------------------------------
    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=30)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subs.discard(q)

    @property
    def subscribers(self) -> int:
        return len(self._subs)

    async def tick(self, on_live: OnLive | None = None) -> None:
        """One broadcast round: send changed quotes, then let the order engine see live prices."""
        dirty, self._dirty = self._dirty, set()
        live, self._live_dirty = self._live_dirty, set()
        if dirty:
            data = json.dumps({s: self.quotes[s].to_json() for s in dirty}, separators=(",", ":"))
            msg = f"event: prices\ndata: {data}\n\n"
            for q in list(self._subs):
                # A stalled browser misses one update; the next one catches it up.
                with contextlib.suppress(asyncio.QueueFull):
                    q.put_nowait(msg)
        if live and on_live is not None:
            await on_live({s: self.quotes[s].price for s in live})

    async def run(self, on_live: OnLive | None = None, interval: float = 1.0) -> None:
        last_flush = self.clock()
        while True:
            await asyncio.sleep(interval)
            try:
                await self.tick(on_live)
                if self.clock() - last_flush >= 30:
                    last_flush = self.clock()
                    await asyncio.to_thread(self.flush_bars)
            except Exception:
                log.exception("price broadcast failed")
