"""Crypto prices from Binance public market data (no API key). See docs/decisions/0001."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from decimal import Decimal
from typing import Any

import httpx
import websockets

from ..assets import CRYPTO, Asset
from ..pricehub import PriceHub

log = logging.getLogger(__name__)

WS_BASE = "wss://stream.binance.com:9443/stream?streams="
# Market-data-only REST host, documented by Binance for public data.
REST_BASE = "https://data-api.binance.vision/api/v3"

KLINE_INTERVALS = {"1m", "15m", "1h", "1d"}


def parse_mini_ticker(msg: dict[str, Any]) -> tuple[str, Decimal, float, Decimal] | None:
    """``{"stream": ..., "data": {"s": "BTCUSDT", "c": close, "o": open24h, "E": ms}}`` -> quote."""
    d = msg.get("data", msg)
    sym = str(d.get("s", ""))
    if not sym.endswith("USDT") or "c" not in d:
        return None
    return sym[:-4], Decimal(str(d["c"])), float(d.get("E", time.time() * 1000)) / 1000, Decimal(str(d["o"]))


async def run_ws(hub: PriceHub, assets: tuple[Asset, ...] = CRYPTO) -> None:
    url = WS_BASE + "/".join(f"{a.upstream.lower()}@miniTicker" for a in assets)
    backoff = 1.0
    while True:
        try:
            async with websockets.connect(url, open_timeout=15, max_size=2**20) as ws:
                log.info("binance: connected (%d streams)", len(assets))
                backoff = 1.0
                async for raw in ws:
                    q = parse_mini_ticker(json.loads(raw))
                    if q is not None:
                        sym, price, ts, ref = q
                        hub.update(sym, price, ts, ref=ref)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # network errors, 24 h forced disconnects, bad frames
            log.warning("binance: %s: %s; reconnecting in %.0fs", type(e).__name__, e, backoff)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60)


class Klines:
    """Historical candles for crypto charts, cached briefly so visitors share one upstream call."""

    def __init__(self, client: httpx.AsyncClient, ttl_s: float = 30) -> None:
        self.client = client
        self.ttl_s = ttl_s
        self._cache: dict[tuple[str, str], tuple[float, list[list[float]]]] = {}
        self._lock = asyncio.Lock()

    async def get(self, asset: Asset, interval: str, limit: int = 300) -> list[list[float]]:
        key = (asset.symbol, interval)
        hit = self._cache.get(key)
        if hit is not None and time.monotonic() - hit[0] < self.ttl_s:
            return hit[1]
        async with self._lock:
            hit = self._cache.get(key)
            if hit is not None and time.monotonic() - hit[0] < self.ttl_s:
                return hit[1]
            r = await self.client.get(
                f"{REST_BASE}/klines", params={"symbol": asset.upstream, "interval": interval, "limit": limit}
            )
            r.raise_for_status()
            rows = [[int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4])] for k in r.json()]
            self._cache[key] = (time.monotonic(), rows)
            return rows
