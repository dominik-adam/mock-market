"""Wallets, orders and the limit-order engine, on top of the pure rules in ``ledger``."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from . import ledger
from .assets import BY_SYMBOL
from .db import Database, iso, now
from .ledger import Fill, Side, TradeError

PriceFn = Callable[[str], Decimal | None]

MAX_OPEN_ORDERS = 50


@dataclass(frozen=True)
class FilledOrder:
    order_id: int
    user_id: int
    symbol: str
    fill: Fill


def _d(x: Any) -> Decimal:
    return Decimal(str(x))


def _asset(symbol: str) -> str:
    sym = symbol.upper()
    if sym not in BY_SYMBOL:
        raise TradeError(f"Unknown asset {symbol!r}")
    return sym


class Trader:
    def __init__(self, db: Database, price: PriceFn, starting_cash: Decimal, fee_rate: Decimal) -> None:
        self.db = db
        self.price = price
        self.starting_cash = starting_cash
        self.fee_rate = fee_rate
        self._board: tuple[float, list[dict[str, Any]]] | None = None

    # --- balances ---------------------------------------------------------------------------------
    @staticmethod
    def _cash(conn: sqlite3.Connection, user_id: int) -> Decimal:
        row = conn.execute("SELECT cash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise TradeError("Unknown user")
        return _d(row["cash"])

    @staticmethod
    def _reserved_cash(conn: sqlite3.Connection, user_id: int) -> Decimal:
        rows = conn.execute(
            "SELECT reserved FROM orders WHERE user_id = ? AND status = 'open' AND side = 'buy'", (user_id,)
        )
        return sum((_d(r["reserved"]) for r in rows), Decimal(0))

    @staticmethod
    def _position(conn: sqlite3.Connection, user_id: int, symbol: str) -> tuple[Decimal, Decimal]:
        row = conn.execute(
            "SELECT qty, cost FROM positions WHERE user_id = ? AND symbol = ?", (user_id, symbol)
        ).fetchone()
        return (Decimal(0), Decimal(0)) if row is None else (_d(row["qty"]), _d(row["cost"]))

    @staticmethod
    def _reserved_qty(conn: sqlite3.Connection, user_id: int, symbol: str) -> Decimal:
        rows = conn.execute(
            "SELECT reserved FROM orders WHERE user_id = ? AND symbol = ? AND status = 'open' AND side = 'sell'",
            (user_id, symbol),
        )
        return sum((_d(r["reserved"]) for r in rows), Decimal(0))

    # --- booking ------------------------------------------------------------------------------------
    def _book(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        symbol: str,
        fill: Fill,
        order_id: int | None,
        note: str | None = None,
    ) -> None:
        cash = self._cash(conn, user_id)
        qty, cost = self._position(conn, user_id, symbol)
        if fill.side == "buy":
            cash -= fill.total
            qty, cost = ledger.apply_buy(qty, cost, fill)
        else:
            cash += fill.total
            qty, cost = ledger.apply_sell(qty, cost, fill)
        if cash < 0:
            raise TradeError("Not enough cash")
        conn.execute("UPDATE users SET cash = ? WHERE id = ?", (str(cash), user_id))
        if qty == 0:
            conn.execute("DELETE FROM positions WHERE user_id = ? AND symbol = ?", (user_id, symbol))
        else:
            conn.execute(
                "INSERT INTO positions(user_id, symbol, qty, cost) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(user_id, symbol) DO UPDATE SET qty = excluded.qty, cost = excluded.cost",
                (user_id, symbol, ledger.qstr(qty), str(cost)),
            )
        conn.execute(
            "INSERT INTO trades(user_id, symbol, side, qty, price, fee, total, order_id, ts, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                symbol,
                fill.side,
                ledger.qstr(fill.qty),
                str(fill.price),
                str(fill.fee),
                str(fill.total),
                order_id,
                iso(now()),
                note,
            ),
        )
        self._board = None

    # --- orders -------------------------------------------------------------------------------------
    def market_order(
        self,
        user_id: int,
        symbol: str,
        side: Side,
        qty: Decimal | None = None,
        amount: Decimal | None = None,
        note: str | None = None,
    ) -> Fill:
        sym = _asset(symbol)
        price = self.price(sym)
        if price is None:
            raise TradeError("No price for this asset yet, try again in a moment")
        with self.db.write() as conn:
            if side == "buy":
                fill = ledger.buy_fill(price, self.fee_rate, qty=qty, amount=amount)
                free = self._cash(conn, user_id) - self._reserved_cash(conn, user_id)
                if fill.total > free:
                    raise TradeError(f"Not enough cash: this costs ${fill.total:,}, you have ${free:,} available")
            else:
                if qty is None:
                    if amount is None:
                        raise TradeError("Give a quantity to sell")
                    qty = ledger.qty_floor(amount / price)
                fill = ledger.sell_fill(price, self.fee_rate, qty)
                held, _ = self._position(conn, user_id, sym)
                free_qty = held - self._reserved_qty(conn, user_id, sym)
                if fill.qty > free_qty:
                    raise TradeError(f"You can sell at most {free_qty.normalize():f} {sym}")
            self._book(conn, user_id, sym, fill, None, note)
            self._snapshot_user(conn, user_id)
        return fill

    def place_limit(
        self, user_id: int, symbol: str, side: Side, qty: Decimal, limit_price: Decimal, note: str | None = None
    ) -> int:
        sym = _asset(symbol)
        if not limit_price.is_finite() or limit_price <= 0:
            raise TradeError("Limit price must be positive")
        with self.db.write() as conn:
            n = conn.execute(
                "SELECT COUNT(*) FROM orders WHERE user_id = ? AND status = 'open'", (user_id,)
            ).fetchone()[0]
            if n >= MAX_OPEN_ORDERS:
                raise TradeError(f"At most {MAX_OPEN_ORDERS} open orders")
            if side == "buy":
                fill = ledger.buy_fill(limit_price, self.fee_rate, qty=qty)
                reserved = fill.total
                free = self._cash(conn, user_id) - self._reserved_cash(conn, user_id)
                if reserved > free:
                    raise TradeError(f"Not enough cash: this order holds ${reserved:,}, you have ${free:,}")
            else:
                fill = ledger.sell_fill(limit_price, self.fee_rate, qty)
                reserved = fill.qty
                held, _ = self._position(conn, user_id, sym)
                free_qty = held - self._reserved_qty(conn, user_id, sym)
                if reserved > free_qty:
                    raise TradeError(f"You can sell at most {free_qty.normalize():f} {sym}")
            cur = conn.execute(
                "INSERT INTO orders(user_id, symbol, side, qty, limit_price, reserved, status, created_at, note) "
                "VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
                (
                    user_id,
                    sym,
                    side,
                    ledger.qstr(fill.qty),
                    str(limit_price),
                    str(reserved) if side == "buy" else ledger.qstr(reserved),
                    iso(now()),
                    note,
                ),
            )
            assert cur.lastrowid is not None
            return cur.lastrowid

    def cancel(self, user_id: int, order_id: int) -> None:
        with self.db.write() as conn:
            cur = conn.execute(
                "UPDATE orders SET status = 'cancelled', closed_at = ? "
                "WHERE id = ? AND user_id = ? AND status = 'open'",
                (iso(now()), order_id, user_id),
            )
            if cur.rowcount == 0:
                raise TradeError("No such open order")

    def fill_limits(self, prices: dict[str, Decimal]) -> list[FilledOrder]:
        """Fill every open limit order that the new live prices cross, at the live price."""
        filled: list[FilledOrder] = []
        if not prices:
            return filled
        marks = ",".join("?" * len(prices))
        with self.db.read() as conn:
            candidates = [
                (r["id"], r["user_id"], r["symbol"], r["side"], _d(r["qty"]), r["note"])
                for r in conn.execute(
                    f"SELECT id, user_id, symbol, side, qty, limit_price, note FROM orders "  # noqa: S608 (placeholders only)
                    f"WHERE status = 'open' AND symbol IN ({marks}) ORDER BY id",
                    list(prices),
                )
                if ledger.crosses(r["side"], prices[r["symbol"]], _d(r["limit_price"]))
            ]
        for oid, uid, sym, side, qty, note in candidates:
            price = prices[sym]
            try:
                with self.db.write() as conn:
                    still = conn.execute("SELECT status FROM orders WHERE id = ?", (oid,)).fetchone()
                    if still is None or still["status"] != "open":
                        continue
                    # Release the reservation first, then book like a market order at the live price.
                    conn.execute("UPDATE orders SET status = 'filled', closed_at = ? WHERE id = ?", (iso(now()), oid))
                    fill = (
                        ledger.buy_fill(price, self.fee_rate, qty=qty)
                        if side == "buy"
                        else ledger.sell_fill(price, self.fee_rate, qty)
                    )
                    self._book(conn, uid, sym, fill, oid, note)
                    self._snapshot_user(conn, uid)
                filled.append(FilledOrder(oid, uid, sym, fill))
            except TradeError:
                with self.db.write() as conn:  # can't happen with correct reservations; don't retry forever
                    conn.execute(
                        "UPDATE orders SET status = 'cancelled', closed_at = ? WHERE id = ?",
                        (iso(now()), oid),
                    )
        return filled

    def reset(self, user_id: int) -> None:
        with self.db.write() as conn:
            for table in ("positions", "orders", "trades", "snapshots"):
                conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))  # noqa: S608 (fixed names)
            conn.execute(
                "UPDATE users SET cash = ?, reset_at = ? WHERE id = ?",
                (str(self.starting_cash), iso(now()), user_id),
            )
            self._snapshot_user(conn, user_id)
        self._board = None

    # --- views ----------------------------------------------------------------------------------------
    def _mark(self, symbol: str, qty: Decimal, cost: Decimal) -> Decimal:
        p = self.price(symbol)
        return cost if p is None else ledger.money(qty * p)  # no price yet: value at cost

    def _equity(self, conn: sqlite3.Connection, user_id: int) -> Decimal:
        eq = self._cash(conn, user_id)
        for r in conn.execute("SELECT symbol, qty, cost FROM positions WHERE user_id = ?", (user_id,)):
            eq += self._mark(r["symbol"], _d(r["qty"]), _d(r["cost"]))
        return eq

    def _snapshot_user(self, conn: sqlite3.Connection, user_id: int) -> None:
        conn.execute(
            "INSERT INTO snapshots(user_id, ts, equity) VALUES (?, ?, ?)",
            (user_id, iso(now()), str(self._equity(conn, user_id))),
        )

    def snapshot_all(self) -> int:
        with self.db.write() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM users")]
            for uid in ids:
                self._snapshot_user(conn, uid)
        return len(ids)

    def portfolio(self, user_id: int) -> dict[str, Any]:
        with self.db.read() as conn:
            cash = self._cash(conn, user_id)
            reserved = self._reserved_cash(conn, user_id)
            positions = []
            invested = Decimal(0)
            for r in conn.execute(
                "SELECT symbol, qty, cost FROM positions WHERE user_id = ? ORDER BY symbol", (user_id,)
            ):
                qty, cost = _d(r["qty"]), _d(r["cost"])
                value = self._mark(r["symbol"], qty, cost)
                invested += value
                price = self.price(r["symbol"])
                positions.append(
                    {
                        "symbol": r["symbol"],
                        "qty": ledger.qstr(qty),
                        "cost": str(cost),
                        "value": str(value),
                        "price": None if price is None else str(price),
                        "avg_price": str(ledger.money(cost / qty)) if qty else "0",
                        "pnl": str(value - cost),
                        "pnl_pct": float((value - cost) / cost * 100) if cost else 0.0,
                        "reserved": ledger.qstr(self._reserved_qty(conn, user_id, r["symbol"])),
                    }
                )
            orders = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, symbol, side, qty, limit_price, reserved, created_at FROM orders "
                    "WHERE user_id = ? AND status = 'open' ORDER BY id DESC",
                    (user_id,),
                )
            ]
        equity = cash + invested
        return {
            "cash": str(cash),
            "available_cash": str(cash - reserved),
            "reserved_cash": str(reserved),
            "invested": str(invested),
            "equity": str(equity),
            "starting_cash": str(self.starting_cash),
            "return_pct": float((equity - self.starting_cash) / self.starting_cash * 100),
            "positions": positions,
            "open_orders": orders,
        }

    def trades(self, user_id: int, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT t.id, t.symbol, t.side, t.qty, t.price, t.fee, t.total, t.ts, t.note, "
                    "CASE WHEN t.order_id IS NULL THEN 'market' ELSE 'limit' END AS type "
                    "FROM trades t WHERE t.user_id = ? ORDER BY t.id DESC LIMIT ?",
                    (user_id, limit),
                )
            ]

    def orders_history(self, user_id: int, limit: int = 100) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT id, symbol, side, qty, limit_price, status, created_at, closed_at FROM orders "
                    "WHERE user_id = ? AND status != 'open' ORDER BY id DESC LIMIT ?",
                    (user_id, limit),
                )
            ]

    def history(self, user_id: int) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = [
                (r["ts"], r["equity"])
                for r in conn.execute("SELECT ts, equity FROM snapshots WHERE user_id = ? ORDER BY ts", (user_id,))
            ]
            live = str(self._equity(conn, user_id))
        out = [{"ts": ts, "equity": eq} for ts, eq in rows]
        out.append({"ts": iso(now()), "equity": live})
        return out

    def leaderboard(self, ttl_s: float = 60, top: int = 100) -> list[dict[str, Any]]:
        if self._board is not None and time.monotonic() - self._board[0] < ttl_s:
            return self._board[1]
        with self.db.read() as conn:
            users = conn.execute(
                "SELECT u.id, u.username, u.reset_at, u.is_bot, COUNT(t.id) AS n FROM users u "
                "LEFT JOIN trades t ON t.user_id = u.id GROUP BY u.id HAVING n > 0 OR u.is_bot = 1"
            ).fetchall()
            rows = []
            for u in users:
                eq = self._equity(conn, u["id"])
                rows.append(
                    {
                        "username": u["username"],
                        "is_bot": bool(u["is_bot"]),
                        "equity": str(eq),
                        "trades": u["n"],
                        "since": u["reset_at"],
                        "return_pct": float((eq - self.starting_cash) / self.starting_cash * 100),
                    }
                )
        rows.sort(key=lambda r: r["return_pct"], reverse=True)
        board = [{"rank": i + 1, **r} for i, r in enumerate(rows[:top])]
        self._board = (time.monotonic(), board)
        return board
