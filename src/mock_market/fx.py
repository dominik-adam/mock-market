"""Display currencies: daily ECB reference rates from Frankfurter (free, no key). See docs/decisions/0002.

Wallets are always kept in USD. Rates only convert what is shown (and what is typed) in the browser.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

log = logging.getLogger(__name__)

URL = "https://api.frankfurter.dev/v1/latest"
CURRENCIES = ("EUR", "CZK", "GBP", "CHF", "PLN", "JPY", "CAD", "AUD")


def parse_rates(body: dict[str, Any]) -> tuple[str, dict[str, float]]:
    """``{"base": "USD", "date": ..., "rates": {...}}`` -> (date, rates for CURRENCIES), sanity-checked."""
    if body.get("base") != "USD":
        raise ValueError("unexpected base currency")
    raw = body.get("rates") or {}
    rates: dict[str, float] = {}
    for code in CURRENCIES:
        v = raw.get(code)
        if isinstance(v, int | float) and 0 < v < 100_000:
            rates[code] = float(v)
    return str(body.get("date", "")), rates


class Fx:
    def __init__(self) -> None:
        self.date = ""
        self.rates: dict[str, float] = {}
        self.fetched_at = 0.0

    def to_json(self) -> dict[str, Any]:
        return {"base": "USD", "date": self.date, "rates": {"USD": 1.0, **self.rates}}

    async def refresh(self, client: httpx.AsyncClient) -> None:
        r = await client.get(URL, params={"base": "USD", "symbols": ",".join(CURRENCIES)})
        r.raise_for_status()
        self.date, self.rates = parse_rates(r.json())
        self.fetched_at = time.time()

    async def run(self, client: httpx.AsyncClient, every_s: float = 6 * 3600) -> None:
        """ECB publishes once per working day; refresh every 6 h, retry sooner after a failure."""
        while True:
            try:
                await self.refresh(client)
                log.info("fx: %d rates for %s", len(self.rates), self.date)
                delay = every_s
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("fx: %s", type(e).__name__)
                delay = 300
            await asyncio.sleep(delay)
