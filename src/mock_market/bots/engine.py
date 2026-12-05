"""Runs the bots: seeds their accounts, builds each one's context, executes its actions.

A bot is an ordinary user row (``is_bot = 1``, with a password hash nobody can log in with), so its trades,
fees, snapshots and leaderboard rank work exactly like a human's.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from ..assets import BY_SYMBOL, us_market_open
from ..db import Database, iso, now
from ..ledger import Side, TradeError
from ..marketdata import MarketData
from ..pricehub import PriceHub
from ..trading import Trader
from .base import Action, BotSpec, Ctx
from .strategies import BOTS, BY_KEY

log = logging.getLogger(__name__)

NO_LOGIN = "!bot"  # not an argon2 hash: verification always fails
ORDER = {"cancel": 0, "sell": 1, "limit_sell": 2, "buy": 3, "limit_buy": 4}


class BotEngine:
    def __init__(self, db: Database, trader: Trader, hub: PriceHub, data: MarketData) -> None:
        self.db = db
        self.trader = trader
        self.hub = hub
        self.data = data
        self.ids: dict[str, int] = {}
        self._summary: tuple[float, list[dict[str, Any]]] | None = None

    # --- accounts -------------------------------------------------------------------------------------
    def seed(self) -> dict[str, int]:
        stamp = iso(now())
        with self.db.write() as conn:
            for spec in BOTS:
                row = conn.execute("SELECT user_id FROM bots WHERE key = ?", (spec.key,)).fetchone()
                if row is not None:
                    self.ids[spec.key] = row["user_id"]
                    conn.execute("UPDATE users SET username = ? WHERE id = ?", (spec.name, row["user_id"]))
                    continue
                cur = conn.execute(
                    "INSERT INTO users(username, pw_hash, cash, created_at, reset_at, is_bot) "
                    "VALUES (?, ?, ?, ?, ?, 1)",
                    (spec.name, NO_LOGIN, str(self.trader.starting_cash), stamp, stamp),
                )
                assert cur.lastrowid is not None
                uid = cur.lastrowid
                conn.execute("INSERT INTO bots(user_id, key) VALUES (?, ?)", (uid, spec.key))
                conn.execute(
                    "INSERT INTO snapshots(user_id, ts, equity) VALUES (?, ?, ?)",
                    (uid, stamp, str(self.trader.starting_cash)),
                )
                self.ids[spec.key] = uid
        return self.ids

    def _row(self, key: str) -> dict[str, Any]:
        with self.db.read() as conn:
            row = conn.execute("SELECT state, status, last_run FROM bots WHERE key = ?", (key,)).fetchone()
        return {"state": "{}", "status": "", "last_run": None} if row is None else dict(row)

    # --- one run --------------------------------------------------------------------------------------
    def context(self, spec: BotSpec, at: datetime) -> Ctx:
        uid = self.ids[spec.key]
        pf = self.trader.portfolio(uid)
        positions = {
            p["symbol"]: Decimal(p["qty"]) - Decimal(p["reserved"])
            for p in pf["positions"]
            if Decimal(p["qty"]) - Decimal(p["reserved"]) > 0
        }
        prices: dict[str, float] = {}
        changes: dict[str, float] = {}
        for sym, q in list(self.hub.quotes.items()):
            if sym not in BY_SYMBOL:
                continue
            prices[sym] = float(q.price)
            chg = q.to_json()["chg"]
            if isinstance(chg, float):
                changes[sym] = chg
        try:
            state = json.loads(self._row(spec.key)["state"])
        except ValueError:
            state = {}
        return Ctx(
            now=at,
            market_open=us_market_open(at),
            cash=float(pf["available_cash"]),
            equity=float(pf["equity"]),
            positions=positions,
            open_orders=pf["open_orders"],
            state=state if isinstance(state, dict) else {},
            prices=prices,
            changes=changes,
            history=self.data.candles,
            fear_greed=self.data.fear_greed,
        )

    def execute(self, spec: BotSpec, actions: list[Action]) -> tuple[int, list[str]]:
        uid = self.ids[spec.key]
        done, errors = 0, []
        for a in sorted(actions, key=lambda a: ORDER[a.kind]):
            note = a.reason[:200] or None
            try:
                if a.kind == "cancel" and a.order_id is not None:
                    self.trader.cancel(uid, a.order_id)
                    continue
                if a.kind == "sell" and a.qty is not None:
                    self.trader.market_order(uid, a.symbol, "sell", qty=a.qty, note=note)
                elif a.kind == "buy" and a.usd is not None:
                    free = Decimal(self.trader.portfolio(uid)["available_cash"])
                    usd = min(Decimal(str(round(a.usd, 2))), (free * Decimal("0.998")).quantize(Decimal("0.01")))
                    if usd < 5:
                        continue
                    self.trader.market_order(uid, a.symbol, "buy", amount=usd, note=note)
                elif a.kind in ("limit_buy", "limit_sell") and a.qty is not None and a.price is not None:
                    side: Side = "buy" if a.kind == "limit_buy" else "sell"
                    price = Decimal(str(a.price))
                    self.trader.place_limit(uid, a.symbol, side, a.qty, price, note=note)
                else:
                    continue
                done += 1
            except TradeError as e:
                errors.append(f"{a.kind} {a.symbol}: {e}")
        return done, errors

    def run_once(self, spec: BotSpec, at: datetime | None = None) -> Ctx:
        """Build the context, decide, execute and save. Sync: call from a worker thread."""
        at = at or datetime.now(UTC)
        ctx = self.context(spec, at)
        try:
            actions = spec.decide(ctx)
        except Exception:  # a strategy bug must not stop the other bots
            log.exception("bot %s failed to decide", spec.key)
            actions = []
            ctx.status = ctx.status or "Something went wrong while thinking; trying again later."
        _, errors = self.execute(spec, actions)
        if errors:
            log.info("bot %s: %s", spec.key, "; ".join(errors))
        with self.db.write() as conn:
            conn.execute(
                "UPDATE bots SET state = ?, status = ?, last_run = ? WHERE key = ?",
                (json.dumps(ctx.state, default=str), ctx.status[:500], iso(at), spec.key),
            )
        self._summary = None
        return ctx

    def due(self, spec: BotSpec, at: datetime) -> bool:
        last = self._row(spec.key)["last_run"]
        if not last:
            return True
        return (at - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() >= spec.every_s - 5

    async def run(self, client: httpx.AsyncClient, tick_s: float = 60, warmup_s: float = 20) -> None:
        await asyncio.sleep(warmup_s)  # let the price feeds fill in first
        while True:
            for spec in BOTS:
                try:
                    at = datetime.now(UTC)
                    if not await asyncio.to_thread(self.due, spec, at):
                        continue
                    await self.data.ensure(client, spec.universe, spec.frames)
                    if spec.key == "fear-greed":
                        await self.data.refresh_fear_greed(client)
                    await asyncio.to_thread(self.run_once, spec, at)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("bot %s run failed", spec.key)
            await asyncio.sleep(tick_s)

    # --- public views ---------------------------------------------------------------------------------
    @staticmethod
    def meta(spec: BotSpec) -> dict[str, Any]:
        return {
            "key": spec.key,
            "name": spec.name,
            "emoji": spec.emoji,
            "color": spec.color,
            "style": spec.style,
            "tagline": spec.tagline,
        }

    def summaries(self, ttl_s: float = 30) -> list[dict[str, Any]]:
        if self._summary is not None and time.monotonic() - self._summary[0] < ttl_s:
            return self._summary[1]
        with self.db.read() as conn:
            counts = {
                r["user_id"]: r["n"] for r in conn.execute("SELECT user_id, COUNT(*) AS n FROM trades GROUP BY user_id")
            }
        out = []
        for spec in BOTS:
            uid = self.ids.get(spec.key)
            if uid is None:
                continue
            pf = self.trader.portfolio(uid)
            eq = Decimal(pf["equity"])
            holdings = sorted(pf["positions"], key=lambda p: Decimal(p["value"]), reverse=True)
            row = self._row(spec.key)
            out.append(
                {
                    **self.meta(spec),
                    "equity": pf["equity"],
                    "return_pct": pf["return_pct"],
                    "cash_pct": float(Decimal(pf["cash"]) / eq * 100) if eq else 100.0,
                    "holdings": [
                        {"symbol": p["symbol"], "pct": float(Decimal(p["value"]) / eq * 100) if eq else 0.0}
                        for p in holdings[:4]
                    ],
                    "trades": counts.get(uid, 0),
                    "status": row["status"],
                    "last_run": row["last_run"],
                }
            )
        self._summary = (time.monotonic(), out)
        return out

    def detail(self, key: str) -> dict[str, Any] | None:
        spec = BY_KEY.get(key)
        uid = self.ids.get(key)
        if spec is None or uid is None:
            return None
        row = self._row(key)
        return {
            **self.meta(spec),
            "rules": list(spec.rules),
            "why": spec.why,
            "risks": spec.risks,
            "source": spec.source,
            "universe": list(spec.universe),
            "every_s": spec.every_s,
            "status": row["status"],
            "last_run": row["last_run"],
            "portfolio": self.trader.portfolio(uid),
            "history": self.trader.history(uid),
            "trades": self.trader.trades(uid, 300),
            "orders": self.trader.orders_history(uid, 50),
        }

    def key_for(self, username: str) -> str | None:
        return next((s.key for s in BOTS if s.name == username), None)
