"""US stock prices from Finnhub's free tier (needs a free API key). See docs/decisions/0001.

- WebSocket: real-time trades for up to 50 symbols (we use 25).
- REST ``/quote`` (60 calls/min): last price and previous close, refreshed every 10 minutes so
  prices and day changes are shown while the market is closed.
"""

from __future__ import annotations

import asyncio
import json
import logging
from decimal import Decimal
from typing import Any

import httpx
import websockets

from ..assets import STOCKS, Asset
from ..pricehub import PriceHub

log = logging.getLogger(__name__)

WS_URL = "wss://ws.finnhub.io"
REST_BASE = "https://finnhub.io/api/v1"


def parse_trades(msg: dict[str, Any]) -> dict[str, tuple[Decimal, float]]:
    """Last trade per symbol from ``{"type": "trade", "data": [{"s", "p", "t" (ms)}, ...]}``."""
    out: dict[str, tuple[Decimal, float]] = {}
    if msg.get("type") != "trade":
        return out
    for tr in msg.get("data") or []:
        try:
            sym, price, ts = str(tr["s"]), Decimal(str(tr["p"])), float(tr["t"]) / 1000
        except (KeyError, ValueError, TypeError, ArithmeticError):
            continue
        if sym not in out or ts >= out[sym][1]:
            out[sym] = (price, ts)
    return out


async def run_ws(hub: PriceHub, api_key: str, assets: tuple[Asset, ...] = STOCKS) -> None:
    backoff = 2.0
    while True:
        try:
            async with websockets.connect(f"{WS_URL}?token={api_key}", open_timeout=15) as ws:
                for a in assets:
                    await ws.send(json.dumps({"type": "subscribe", "symbol": a.upstream}))
                log.info("finnhub: connected (%d symbols)", len(assets))
                backoff = 2.0
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("type") == "error":
                        log.warning("finnhub: %s", msg.get("msg"))
                    for sym, (price, ts) in parse_trades(msg).items():
                        hub.update(sym, price, ts)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # the token is in the URL: never log the URL itself
            log.warning("finnhub ws: %s; reconnecting in %.0fs", type(e).__name__, backoff)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 120)


async def refresh_quotes(
    hub: PriceHub,
    client: httpx.AsyncClient,
    api_key: str,
    assets: tuple[Asset, ...] = STOCKS,
    every_s: float = 600,
    spacing_s: float = 1.5,
) -> None:
    while True:
        ok = 0
        for a in assets:
            try:
                r = await client.get(f"{REST_BASE}/quote", params={"symbol": a.upstream, "token": api_key})
                r.raise_for_status()
                d = r.json()
                price, prev, ts = (
                    Decimal(str(d.get("c") or 0)),
                    Decimal(str(d.get("pc") or 0)),
                    float(d.get("t") or 0),
                )
                if price > 0:
                    hub.update(a.symbol, price, ts or None, ref=prev if prev > 0 else None, live=False)
                    ok += 1
            except asyncio.CancelledError:
                raise
            except Exception as e:
                status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else type(e).__name__
                log.warning("finnhub quote %s: %s", a.symbol, status)
            await asyncio.sleep(spacing_s)
        log.info("finnhub: refreshed %d/%d quotes", ok, len(assets))
        await asyncio.sleep(every_s)
