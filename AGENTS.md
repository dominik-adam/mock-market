# AGENTS.md — `mock-market`

Build brief for coding agents. Read fully before starting.

## Goal

Paper trading at live prices: visitors sign up (username + password), get **$100,000 of imaginary
money**, and buy and sell 16 cryptocurrencies, 23 US stocks and 7 ETFs at live market prices, with market and
limit orders. Wallets persist. Leaderboard, candle charts and a portfolio-value chart, and 21 public
trading bots with distinct strategies.
Live at `https://trade.dominikadam.sk` (owner decisions, 2026-12-05).

## Portfolio rules (shared by every repo)

This repo is one piece of Dominik Adam's AI-engineering portfolio (github.com/dominik-adam). The goal of
the whole portfolio is to get hired as an **AI engineer (applications)**: show that the author can build,
**measure** and ship AI systems. Repos are loosely connected: each one must build, run and be useful on
its own; integrations with sibling repos are optional and documented.

**Sibling repos:** `infra` (VPS, Caddy, deploy workflow, status page), `dominikadam.sk` (gallery),
`race-control` (RAG), `pit-wall` (agent, Java), `scrutineer` (eval tool), `model-gateway` (LLM gateway),
`suspect-lm` (fine-tuned model), `interrogation` (game), `llm-poh` (learning site), `dominik-adam` (profile).

### Hard constraints
- **0 EUR running cost.** Use open-source models, Ollama, or free API tiers (Gemini, Groq, Mistral
  "Experiment", GitHub Models, OpenRouter `:free` models). Never require a paid key. A Claude Pro
  subscription is **not** an API key and must never be wired into an app.
- **Runs locally without any API key** (Ollama or a local model), so a reviewer can clone and run it.
- Free-tier limits are real: cache responses, rate-limit public endpoints, degrade gracefully.
- Before relying on any external API, model licence or free tier, **verify its current terms, limits and
  licence at build time** and record what you found (with the date) in `docs/decisions/`.
- Local dev GPU is an RTX 3050 Ti laptop (4 GB VRAM). Heavy training goes to free Kaggle/Colab.
- Production host: a single VPS with **4 GB RAM**, apps on `*.dominikadam.sk`. Every container has a
  memory limit. No LLM inference on the VPS except the small quantized model served by `model-gateway`.
- Public demos call LLMs through `model-gateway` (OpenAI-compatible) when deployed; locally they call
  Ollama directly. The LLM base URL / model / key come from environment variables.

### Engineering standards
- **README sells the project:** problem, live link or GIF, architecture diagram (Mermaid), results with
  real numbers, trade-offs considered, how to run. Many reviewers only read the README. Keep it honest:
  never invent numbers; placeholders stay visibly marked `TBD` until measured.
- **Evals and tests are the differentiator.** Every AI behaviour has a measured metric. Unit tests for
  deterministic code. CI on GitHub Actions runs lint, type checks and tests on every push and PR.
- Python: 3.12+, `uv`, `ruff` (lint + format), `mypy --strict` or `pyright`, `pytest`.
  TypeScript: `strict`, ESLint, Prettier, Vitest. Java: Gradle, JUnit 5, Spotless.
- Config via environment variables; commit `.env.example`, never `.env` or secrets.
- Docker images are built in CI **for `linux/arm64` (the VPS is ARM)** and pushed to GHCR; the VPS never builds. Deployment goes through the
  reusable workflow in the `infra` repo.
- `portfolio.json` at the repo root stays up to date (feeds the gallery card; schema in the
  `dominikadam.sk` repo). Update `headline_metric` when real results exist.
- Architecture decisions go in `docs/decisions/NNNN-title.md` (short ADRs).
- Licence: MIT for code unless the brief says otherwise. Respect data/model licences and say so in the README.
- Commits: small, conventional-commit style messages. Never add `Co-Authored-By` or "Generated with" lines.

### How to work in this repo
1. Read this whole file first. Work milestone by milestone, in order.
2. A milestone is done only when **all** its acceptance criteria pass and CI is green.
3. When a decision is not covered here, pick the simplest option that keeps the constraints above,
   write a short ADR, and continue. Ask the owner only for things that are genuinely theirs to decide
   (accounts, secrets, spending, public posting).
4. Keep the README in sync with what actually exists.

## Architecture (keep it this simple)

- One container, one uvicorn worker: FastAPI + SQLite (WAL) in `/data`, the built React app served by
  FastAPI. Live prices, the SSE fan-out and the limit-order engine live in that one process.
- Upstream feeds: Binance public WebSocket (crypto, no key) and Finnhub free WebSocket + `/quote`
  (stocks, `FINNHUB_API_KEY`). The server is the only upstream consumer, whatever the traffic.
- Money is `Decimal`, stored as TEXT, cents for cash and 8 decimals for quantities. All trading rules
  live in `src/mock_market/ledger.py` (pure, unit-tested); `trading.py` books them in SQLite with
  `BEGIN IMMEDIATE` transactions.
- Display currencies (ADR 0002): wallets stay in USD; the browser converts at ECB rates from `/api/fx`.
- Trading bots (ADR 0003): 21 bot users run by `bots/engine.py`; strategies in `bots/strategies.py` are
  pure `decide(ctx) -> actions` functions. History: Binance klines and Tiingo daily bars
  (`TIINGO_API_KEY`, stored in `daily_bars`), via `marketdata.py`.
- Without `FINNHUB_API_KEY` the app runs crypto-only; with `MM_FEEDS=0` it runs with no network at all
  (tests).

## Rules

- Never log the Finnhub or Tiingo token (it is a URL query parameter: `httpx` request logging stays at WARNING).
- No PII: usernames only, no email. Accounts can be deleted by their owner.
- Memory limit 256 MB on the VPS; port 8105 (infra `docs/ports.md`).
- Every change to trading rules comes with a ledger test.
