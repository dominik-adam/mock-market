# 0002: Display currencies via ECB rates (Frankfurter); wallets stay in USD

Date: 2026-12-05. Status: accepted.

## Context

The owner asked for an option to change the currency. Every price source quotes in USD (or USDT).

## Decision

- Wallets, orders, the database and the API stay in **USD**. The currency choice is a **display
  setting** in the browser (remembered in `localStorage`): every shown amount is converted, and cash
  amounts and limit prices typed in the trade form are converted back to USD before they are sent.
- Rates: **Frankfurter** (`api.frankfurter.dev/v1/latest?base=USD`), which republishes the European
  Central Bank's daily reference rates. Free, no API key. Checked 2026-12-05: it answered with
  EUR, CZK, GBP, CHF, PLN, JPY, CAD, AUD and others for the latest working day.
- The server fetches the rates every 6 hours (ECB publishes once per working day) and serves them at
  `/api/fx`; browsers never call Frankfurter directly. If the fetch fails, only USD is offered.

## Consequences

- No currency risk inside the game: switching currency never changes what a wallet is worth in USD,
  so the leaderboard stays comparable.
- Shown values move slightly with the daily rate, and weekend rates are Friday's.
