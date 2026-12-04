"""Pure trading maths: no I/O, so every rule is unit-tested directly.

Money is ``Decimal`` rounded to cents; quantities are ``Decimal`` with 8 decimal places, which allows
fractional shares and satoshi-sized crypto amounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Literal

CENT = Decimal("0.01")
QTY_STEP = Decimal("0.00000001")
MIN_NOTIONAL = Decimal("1.00")

Side = Literal["buy", "sell"]


class TradeError(ValueError):
    """A trade that breaks a rule; the message is shown to the user."""


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def qstr(x: Decimal) -> str:
    """Quantity as plain text without trailing zeros: 1.50000000 -> '1.5'."""
    return format(x.normalize(), "f") if x else "0"


def qty_floor(x: Decimal) -> Decimal:
    return x.quantize(QTY_STEP, rounding=ROUND_DOWN)


@dataclass(frozen=True)
class Fill:
    side: Side
    qty: Decimal
    price: Decimal
    notional: Decimal  # qty * price, in cents
    fee: Decimal
    total: Decimal  # cash that leaves (buy) or arrives (sell), fee included


def _check_price(price: Decimal) -> None:
    if not price.is_finite() or price <= 0:
        raise TradeError("No valid price for this asset right now")


def _check_qty(qty: Decimal) -> Decimal:
    if not qty.is_finite() or qty <= 0:
        raise TradeError("Quantity must be positive")
    q = qty_floor(qty)
    if q <= 0:
        raise TradeError("Quantity is below the smallest step (0.00000001)")
    return q


def buy_fill(price: Decimal, fee_rate: Decimal, *, qty: Decimal | None = None, amount: Decimal | None = None) -> Fill:
    """A buy of ``qty`` units, or of as many units as ``amount`` USD (fee included) pays for."""
    _check_price(price)
    if (qty is None) == (amount is None):
        raise TradeError("Give either a quantity or a USD amount")
    if amount is not None:
        if not amount.is_finite() or amount <= 0:
            raise TradeError("Amount must be positive")
        # One cent of headroom absorbs rounding of notional and fee, so total never exceeds amount.
        budget = money(amount) - CENT
        qty = qty_floor(budget / (price * (1 + fee_rate)))
        if qty <= 0:
            raise TradeError("Amount is too small to buy any of this asset")
    assert qty is not None
    q = _check_qty(qty)
    notional = money(q * price)
    if notional < MIN_NOTIONAL:
        raise TradeError(f"Minimum order is ${MIN_NOTIONAL}")
    fee = money(notional * fee_rate)
    return Fill("buy", q, price, notional, fee, notional + fee)


def sell_fill(price: Decimal, fee_rate: Decimal, qty: Decimal) -> Fill:
    _check_price(price)
    q = _check_qty(qty)
    notional = money(q * price)
    if notional < MIN_NOTIONAL:
        raise TradeError(f"Minimum order is ${MIN_NOTIONAL}")
    fee = money(notional * fee_rate)
    return Fill("sell", q, price, notional, fee, notional - fee)


def buy_reservation(qty: Decimal, limit_price: Decimal, fee_rate: Decimal) -> Decimal:
    """Cash held by an open limit buy: the worst case is a fill exactly at the limit."""
    return buy_fill(limit_price, fee_rate, qty=qty).total


def apply_buy(pos_qty: Decimal, pos_cost: Decimal, fill: Fill) -> tuple[Decimal, Decimal]:
    return pos_qty + fill.qty, pos_cost + fill.total


def apply_sell(pos_qty: Decimal, pos_cost: Decimal, fill: Fill) -> tuple[Decimal, Decimal]:
    """Remove ``fill.qty`` from a position; cost basis shrinks proportionally (average cost)."""
    if fill.qty > pos_qty:
        raise TradeError("You don't own that much")
    left = pos_qty - fill.qty
    if left == 0:
        return Decimal(0), Decimal(0)
    return left, money(pos_cost * left / pos_qty)


def crosses(side: Side, price: Decimal, limit_price: Decimal) -> bool:
    """Whether a limit order is marketable at ``price``."""
    return price <= limit_price if side == "buy" else price >= limit_price
