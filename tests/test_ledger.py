from __future__ import annotations

from decimal import Decimal as D

import pytest

from mock_market import ledger
from mock_market.charts import rollup
from mock_market.ledger import TradeError

FEE = D("0.001")


def test_buy_by_quantity_charges_fee() -> None:
    f = ledger.buy_fill(D("200"), FEE, qty=D("10"))
    assert (f.qty, f.notional, f.fee, f.total) == (D("10"), D("2000.00"), D("2.00"), D("2002.00"))


def test_buy_by_amount_never_exceeds_amount() -> None:
    for amount in ["1000", "1234.56", "99999.99", "5"]:
        for price in ["50000", "0.00001234", "3.3333", "187.42"]:
            try:
                f = ledger.buy_fill(D(price), FEE, amount=D(amount))
            except TradeError:
                continue
            assert f.total <= D(amount)
            assert f.qty == f.qty.quantize(ledger.QTY_STEP)


def test_buy_by_amount_fractional_bitcoin() -> None:
    f = ledger.buy_fill(D("50000"), FEE, amount=D("1000"))
    assert f.qty == D("0.01997982")
    assert f.total <= D("1000")


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"qty": D(1), "amount": D(1)},
        {"qty": D(0)},
        {"qty": D(-1)},
        {"amount": D(0)},
        {"qty": D("0.000000001")},
    ],
)
def test_buy_rejects_bad_input(kwargs: dict[str, D]) -> None:
    with pytest.raises(TradeError):
        ledger.buy_fill(D("100"), FEE, **kwargs)


def test_minimum_notional() -> None:
    with pytest.raises(TradeError, match="Minimum"):
        ledger.buy_fill(D("100"), FEE, qty=D("0.005"))
    with pytest.raises(TradeError, match="Minimum"):
        ledger.sell_fill(D("100"), FEE, D("0.005"))


def test_no_price() -> None:
    with pytest.raises(TradeError):
        ledger.buy_fill(D(0), FEE, qty=D(1))
    with pytest.raises(TradeError):
        ledger.sell_fill(D("NaN"), FEE, D(1))


def test_sell_deducts_fee() -> None:
    f = ledger.sell_fill(D("210"), FEE, D("10"))
    assert (f.notional, f.fee, f.total) == (D("2100.00"), D("2.10"), D("2097.90"))


def test_average_cost_basis() -> None:
    qty, cost = ledger.apply_buy(D(0), D(0), ledger.buy_fill(D("100"), FEE, qty=D(10)))
    qty, cost = ledger.apply_buy(qty, cost, ledger.buy_fill(D("200"), FEE, qty=D(10)))
    assert (qty, cost) == (D(20), D("3003.00"))
    qty, cost = ledger.apply_sell(qty, cost, ledger.sell_fill(D("300"), FEE, D(5)))
    assert (qty, cost) == (D(15), D("2252.25"))
    qty, cost = ledger.apply_sell(qty, cost, ledger.sell_fill(D("300"), FEE, D(15)))
    assert (qty, cost) == (D(0), D(0))


def test_cannot_sell_more_than_held() -> None:
    with pytest.raises(TradeError):
        ledger.apply_sell(D(1), D(100), ledger.sell_fill(D(100), FEE, D(2)))


def test_reservation_covers_any_fill_at_or_below_limit() -> None:
    reserved = ledger.buy_reservation(D("3"), D("100"), FEE)
    for p in ["100", "99.99", "50", "0.5"]:
        assert ledger.buy_fill(D(p), FEE, qty=D(3)).total <= reserved


def test_crosses() -> None:
    assert ledger.crosses("buy", D(99), D(100)) and ledger.crosses("buy", D(100), D(100))
    assert not ledger.crosses("buy", D(101), D(100))
    assert ledger.crosses("sell", D(101), D(100)) and not ledger.crosses("sell", D(99), D(100))


def test_rollup() -> None:
    bars = [(0, 1.0, 2.0, 0.5, 1.5), (60, 1.5, 3.0, 1.0, 2.5), (900, 2.5, 2.6, 2.4, 2.4)]
    assert rollup(bars, 900) == [(0, 1.0, 3.0, 0.5, 2.5), (900, 2.5, 2.6, 2.4, 2.4)]
