# 0001: Market data from Binance (crypto) and Finnhub (US stocks)

Date: 2026-12-05. Status: accepted.

## Context

The app needs live prices for ~40 assets at 0 EUR, for any number of visitors, on a 4 GB VPS.

## Decision

- **Crypto: Binance public market data.** Combined WebSocket stream of `<pair>@miniTicker` for 15
  USDT pairs (`wss://stream.binance.com:9443/stream?streams=...`); no API key is needed for public
  market streams. Candles from the market-data REST host `data-api.binance.vision/api/v3/klines`,
  cached 30 s per symbol and interval. USDT is treated as USD.
- **US stocks: Finnhub free tier** with a free API key. Real-time trades over WebSocket and `/quote`
  (last price + previous close) every 10 minutes, spaced 1.5 s apart (25 calls per 10 min).
- The **server is the only consumer** of both feeds and pushes coalesced updates (≤ 1 per second) to
  browsers over SSE, so visitor count never touches a third-party limit.

## What was checked (2026-12-05)

- Binance Spot docs: public market streams on `stream.binance.com:9443`, combined streams via
  `/stream?streams=`, a connection is dropped after 24 h (we reconnect with backoff), and clients may
  send at most 5 messages per second (we send none after connecting).
- Finnhub free tier, from several third-party summaries (the official pricing page could not be read
  automatically): WebSocket limited to **50 symbols** (we use 25), REST about **60 calls/min**, and
  **historical stock candles are premium** (HTTP 403 on the free plan).
  → Stock charts are built from our own 1-minute bars recorded from live trades (kept 30 days).
  **Re-check the official Finnhub pricing page when changing the stock list.**

## Consequences

- Stock charts start empty after launch and fill in during US trading hours.
- Outside US market hours stocks show the last price; market orders fill at it, limit orders wait for
  a live trade. Exchange holidays are not modelled (a holiday just has no ticks).
- Prices are for a game: no guarantees of accuracy, shown with attribution in the footer.
