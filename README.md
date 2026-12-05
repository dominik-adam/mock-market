# mock-market

Trade the real market with fake money. Sign up with just a username, get **$100,000 of imaginary
cash**, and buy or sell 16 cryptocurrencies, 23 US stocks and 7 ETFs (S&P 500, Nasdaq-100, Dow, gold…) at
**live prices**. Use market orders or
limit orders ("buy BTC if it drops to $40,000"). Your wallet is still there next time, and a
leaderboard shows who's doing best, against **21 trading bots** that play with their own $100,000.

> **Live:** [trade.dominikadam.sk](https://trade.dominikadam.sk)

![Markets page: live prices and 24 h changes for crypto and US stocks](docs/screenshot.jpg)

## What you can do

- **Live prices:** crypto updates every second, US stocks on every trade while the market is open.
  Prices flash green or red as they move.
- **Market orders:** buy by dollar amount or by quantity, fractional shares and coins included
  (8 decimals). A 0.1 % fee keeps it honest.
- **Limit orders:** the server watches the live price and fills the order as soon as the price
  crosses your limit. Until then the cash (or the coins) stay reserved, so you can't spend them twice.
  You get a notification when an order fills, even if you're on another page.
- **Portfolio:** holdings with average cost and live P&L, the wallet's value over time, open orders,
  trade history. You can reset to $100,000 or delete the account.
- **Charts:** candles for 1 m / 15 m / 1 h / 1 d that keep updating live.
- **Leaderboard:** ranked by return at live prices, humans and bots together (filter either).
- **21 trading bots**, each with a public page: its rules, why it should work, what can go wrong, its
  holdings, value chart and every trade with the reason it made it.
- **Your currency:** show everything in USD, EUR, CZK, GBP, CHF, PLN, JPY, CAD or AUD at the daily
  ECB rate. Wallets stay in USD, so switching never changes what you own
  ([ADR 0002](docs/decisions/0002-display-currencies.md)).

## The bots

Twenty strategies from published trading research, deliberately different from each other, plus one
hamster. They trade by the same rules and fees as humans, long only, and never trade stocks while the
US market is closed ([ADR 0003](docs/decisions/0003-trading-bots.md)).

| Style | Bots |
|---|---|
| Passive benchmarks | 🧘 Index Monk (VOO buy and hold), 💎 Diamond Hands (60/40 BTC/ETH), 📅 Steady Stacker (daily DCA), ⚖️ The Rebalancer (40/20/20/20 with drift bands) |
| Trend following | 🐢 The Turtle (Donchian breakouts, ATR sizing), ✨ Golden Cross (50/200-day), 📈 Faber Timer (10-month SMA), 🌊 Trend Surfer (time-series momentum, vol-scaled), 📡 MACD Crosser (4h), 🏔️ Breakout Hunter (7-day highs, trailing stop) |
| Momentum | 🚀 Momentum Rotator (weekly top-3 coins), 🥊 Dual Momentum (SPY/QQQ/IWM or gold) |
| Mean reversion | 🎯 RSI Sniper (RSI(2) dips above the 200-day), 🎈 Band Bouncer (Bollinger), 🛒 Dip Buyer (−3% stock days), 🔄 The Contrarian (24h losers) |
| Market making | 🕸️ Grid Weaver (limit-order grid on BTC/ETH) |
| Risk-based | 🛡️ Risk Parity (inverse volatility), 🎚️ Vol Target (15% volatility target) |
| Sentiment | 😱 Fear & Greed (alternative.me index) |
| Chaos | 🐹 Peanut the Hamster (random, the control group) |

Each strategy is a pure function `decide(context) -> actions`, tested on synthetic up- and down-trends,
missing history and closed markets. History comes from Binance klines (crypto) and Tiingo daily bars
(stocks, free key). None of this guarantees a profit; that's what the leaderboard is for.

## How it works

```mermaid
flowchart LR
  subgraph up["Upstream (free)"]
    BN["Binance WebSocket<br/>16 crypto pairs, no key"]
    FH["Finnhub WebSocket + /quote<br/>23 US stocks + 7 ETFs, free key"]
  end
  subgraph app["One container (FastAPI, one worker)"]
    HUB["PriceHub<br/>last prices, 1-min bars"]
    ENG["Limit-order engine"]
    BOT["Bot engine<br/>21 strategies"]
    API["REST API<br/>auth, orders, portfolio"]
    DB[("SQLite (WAL)<br/>/data")]
  end
  BN --> HUB
  FH --> HUB
  HUB -->|"live ticks, 1/s"| ENG
  ENG --> DB
  BOT -->|"orders via the same Trader"| DB
  HIST["Binance klines, Tiingo daily bars,<br/>Fear & Greed index"] --> BOT
  API --> DB
  HUB -->|"SSE: changed prices, ≤ 1 msg/s"| B["Browsers (React)"]
  ENG -->|"SSE: 'your order filled'"| B
  B --> API
```

- **One upstream connection, any number of visitors.** The server holds the only Binance and Finnhub
  connections and fans prices out over Server-Sent Events. Updates are coalesced to at most one
  message per second per browser, with only the symbols that changed, so traffic never touches a
  free-tier limit ([ADR 0001](docs/decisions/0001-data-sources.md)).
- **Money is never a float.** Cash and quantities are `Decimal`, stored as text, rounded to cents and
  to 8 decimals. All trading rules are pure functions in [`ledger.py`](src/mock_market/ledger.py):
  fees, buying by amount (never exceeding it), average cost basis and limit-order reservations.
- **No double spending.** Every order runs in a `BEGIN IMMEDIATE` SQLite transaction that checks the
  *available* balance (cash minus what open limit orders hold) before booking.
- **Stock candles are recorded, not fetched.** Finnhub's free plan has no historical candles, so
  live trades are folded into 1-minute bars and kept for 30 days. Crypto candles come from Binance.
- **Accounts without personal data:** username + password (argon2id), server-side sessions in an
  HttpOnly cookie, per-IP rate limits on sign-up and login, and a custom-header CSRF check. No email.

## Trade-offs

- **Single process, single worker.** Prices, SSE and the order engine share memory, so there's no
  Redis or message queue. That's plenty for a demo on a 4 GB VPS, but it doesn't scale horizontally.
- **Fills at the next live price, not the order book.** Limit orders fill at the first live price
  that crosses the limit (which can be better than the limit), with no slippage or partial fills.
- **Stocks outside market hours** show the last trade; market orders fill at it, and limit orders
  wait for the next live trade. Exchange holidays aren't modelled.
- **SSE instead of WebSockets** to the browser: one-way is all that's needed, it reconnects by
  itself, and it passes through the reverse proxy unchanged.

## Results

| | |
|---|---|
| Tests | 136 backend (pytest), 5 frontend (Vitest) |
| Container RAM on the VPS | 45 MB of the 256 MB limit (40 live feeds, `docker stats`, 2026-12-05) |
| Image size | 72 MB (Alpine, arm64) |

Tests cover the trading rules (fees, amount buys, average cost, reservations, overselling), the feed
parsers, the price hub (stale ticks, coalesced fan-out, minute bars) and the API end to end (sign-up,
login, market and limit orders, cancel, isolation between users, leaderboard, reset, account deletion),
the indicators, and every bot strategy in four market scenarios plus the bot engine end to end.

## Run it

Needs Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 24. No API key needed: without
`FINNHUB_API_KEY` it runs crypto-only, and without `TIINGO_API_KEY` the stock bots wait for history.

```bash
uv sync
cd frontend && npm ci && npm run build && cd ..
MM_COOKIE_SECURE=0 uv run uvicorn mock_market.main:app --port 8765   # http://localhost:8765
```

For frontend work, run `npm run dev` in `frontend/` (Vite proxies `/api` to port 8765).
Or run the production image: `docker compose up --build` → http://localhost:8080.

```bash
uv run pytest && uv run ruff check . && uv run mypy       # backend
cd frontend && npm test && npm run lint && npm run typecheck
```

Settings are in [`.env.example`](.env.example).

## Deploy

CI builds a `linux/arm64` image on an ARM runner, pushes it to GHCR and deploys it through the
reusable workflow in [infra](https://github.com/dominik-adam/infra) (restricted SSH deploy gate,
health check, automatic rollback). On the VPS it listens on `127.0.0.1:8105` behind Caddy, with a
256 MB memory limit and its SQLite volume in the nightly backup.

## Licence and data

Code: MIT. Market data: Binance public market data, Finnhub and Tiingo; the Crypto Fear & Greed Index
by alternative.me. Shown for a game with imaginary money. Not investment advice.
