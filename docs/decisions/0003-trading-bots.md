# 0003: Trading bots and their price history

Date: 2026-12-05. Status: accepted.

## Context

The owner asked for about 20 bots with distinct strategies "like a real trading agent that wants to
profit", plus one random bot named after an animal, all public and clickable. Strategies need price
history (moving averages, breakouts, volatility), which the live feeds don't provide for stocks.

## Decision

- **21 bots** (`src/mock_market/bots/strategies.py`): 20 strategies from published research, spread over
  passive, trend, momentum, mean reversion, market making (grid), risk-based and sentiment styles, plus
  Peanut the Hamster, a random control group. Every bot shows its rules, why it should work, what can go
  wrong and its source.
- **Bots are ordinary users** (`users.is_bot = 1`, an unusable password hash, a name with a space so it
  can't clash with a username). They trade through the same `Trader` with the same fees, cash checks and
  limit-order engine, so their results are directly comparable with humans'. Every trade stores the
  bot's reason (`trades.note`).
- **Strategies are pure functions** `decide(ctx) -> list[Action]`: no I/O, easy to test with synthetic
  candles. The engine (`bots/engine.py`) fetches data, builds the context, executes the actions (sells
  before buys, buys clamped to available cash) and saves the bot's JSON state and a one-line status.
- **Long only, no leverage**, because the exchange has neither.
- **Stock orders only while the US market is open.** Humans can trade stocks at the last price after
  hours; bots don't, so they can't exploit stale prices.

## Data sources (terms checked on 2026-12-05)

| Data | Source | Terms / limits |
|---|---|---|
| Crypto candles 1h/4h/1d | Binance public market data `data-api.binance.vision/api/v3/klines` | No key; weight-based limits far above our ~40 requests per few minutes (cached 5-30 min). |
| Stock/ETF daily candles | [Tiingo](https://api.tiingo.com/documentation) end-of-day API, free plan | Free key; about 50 requests/hour, 1,000/day, 500 unique symbols/month; adjusted OHLC. We fetch 30 symbols once per trading day, one request every 75 s, and store the bars in SQLite (`daily_bars`), so restarts don't refetch. |
| Crypto Fear & Greed Index | [alternative.me](https://alternative.me/crypto/fear-and-greed-index/) `/fng/` | Free, no key; refreshed hourly; credited on the bot page. |

Rejected: Stooq (now behind a JavaScript challenge), Yahoo Finance (unofficial, terms forbid this use),
Finnhub candles (not on the free plan), Alpha Vantage (25 requests/day).

Without `TIINGO_API_KEY` the stock strategies show "waiting for price history" and the crypto bots trade
normally.

## Honest caveat

The strategies come from research that found an edge in historical data, often before costs and over
decades. None is guaranteed to make money over the weeks or months this demo runs; buy-and-hold bots are
included as benchmarks, and the hamster shows how much of a leaderboard is luck.

## Research basis

- Hurst, Ooi & Pedersen, A Century of Evidence on Trend-Following Investing (2017); Moskowitz, Ooi &
  Pedersen, Time Series Momentum (2012); [Quantpedia: asset-class trend following](https://quantpedia.com/strategies/asset-class-trend-following).
- Faber, A Quantitative Approach to Tactical Asset Allocation (2007); Antonacci, Dual Momentum (2014).
- Liu, Tsyvinski & Wu, Common Risk Factors in Cryptocurrency (2022); [crypto technical-rule studies](https://ar5iv.labs.arxiv.org/html/2009.12155).
- Connors & Alvarez, Short Term Trading Strategies That Work (2008); Jegadeesh (1990) and Lehmann (1990)
  on short-term reversal.
- Moreira & Muir, Volatility-Managed Portfolios (2017); Asness, Frazzini & Pedersen, Leverage Aversion
  and Risk Parity (2012).
