from __future__ import annotations

from decimal import Decimal as D

from fastapi.testclient import TestClient

from mock_market.pricehub import PriceHub

from .conftest import signup


def svc(c: TestClient):  # type: ignore[no-untyped-def]
    return c.app.state.svc  # type: ignore[attr-defined]


def test_health_and_assets(client: TestClient) -> None:
    assert client.get("/health").json()["ok"] is True
    body = client.get("/api/assets").json()
    btc = next(a for a in body["assets"] if a["symbol"] == "BTC")
    assert btc["quote"]["p"] == "50000" and round(btc["quote"]["chg"], 2) == 2.04


def test_signup_login_logout(client: TestClient) -> None:
    assert client.get("/api/me").json() == {"username": None}
    signup(client)
    assert client.get("/api/me").json() == {"username": "alice"}
    assert client.post("/api/auth/signup", json={"username": "ALICE", "password": "whatever1"}).status_code == 400
    client.post("/api/auth/logout")
    assert client.get("/api/portfolio").status_code == 401
    assert client.post("/api/auth/login", json={"username": "alice", "password": "wrong pass"}).status_code == 400
    assert client.post("/api/auth/login", json={"username": "alice", "password": "correct horse"}).status_code == 200
    assert client.get("/api/portfolio").json()["cash"] == "100000"


def test_bad_signups(client: TestClient) -> None:
    for name, pw in [("a", "longenough"), ("bad name", "longenough"), ("bob", "short")]:
        assert client.post("/api/auth/signup", json={"username": name, "password": pw}).status_code == 400


def test_csrf_header_required(client: TestClient) -> None:
    r = client.post(
        "/api/auth/signup",
        json={"username": "bob", "password": "longenough"},
        headers={"X-Requested-With": ""},
    )
    assert r.status_code == 403


def test_market_buy_and_sell(client: TestClient, hub: PriceHub) -> None:
    signup(client)
    r = client.post("/api/orders", json={"symbol": "btc", "side": "buy", "amount": "10000"})
    assert r.status_code == 200, r.text
    qty = D(r.json()["qty"])
    p = client.get("/api/portfolio").json()
    assert D(p["cash"]) >= D("90000") and p["positions"][0]["symbol"] == "BTC"
    hub.update("BTC", D("55000"), 2000.0)
    p = client.get("/api/portfolio").json()
    assert D(p["positions"][0]["pnl"]) > D("900")
    r = client.post("/api/orders", json={"symbol": "BTC", "side": "sell", "qty": str(qty)})
    assert r.status_code == 200, r.text
    p = client.get("/api/portfolio").json()
    assert p["positions"] == [] and D(p["cash"]) > D("100900")
    assert len(client.get("/api/trades").json()["trades"]) == 2


def test_cannot_overspend_or_oversell(client: TestClient) -> None:
    signup(client)
    r = client.post("/api/orders", json={"symbol": "AAPL", "side": "buy", "qty": "1000"})
    assert r.status_code == 400 and "Not enough cash" in r.json()["detail"]
    r = client.post("/api/orders", json={"symbol": "AAPL", "side": "sell", "qty": "1"})
    assert r.status_code == 400
    r = client.post("/api/orders", json={"symbol": "ZZZ", "side": "buy", "qty": "1"})
    assert r.status_code == 400
    r = client.post("/api/orders", json={"symbol": "AAPL", "side": "buy", "qty": "NaN"})
    assert r.status_code == 422


def test_limit_order_reserves_then_fills(client: TestClient, hub: PriceHub) -> None:
    signup(client)
    r = client.post(
        "/api/orders",
        json={"symbol": "BTC", "side": "buy", "type": "limit", "qty": "1", "limit_price": "45000"},
    )
    assert r.status_code == 200, r.text
    p = client.get("/api/portfolio").json()
    assert p["reserved_cash"] == "45045.00" and p["available_cash"] == "54955.00"
    # The reservation blocks spending the same cash twice.
    r = client.post("/api/orders", json={"symbol": "BTC", "side": "buy", "amount": "60000"})
    assert r.status_code == 400
    trader = svc(client).trader
    assert trader.fill_limits({"BTC": D("46000")}) == []
    filled = trader.fill_limits({"BTC": D("44000")})
    assert len(filled) == 1 and filled[0].fill.price == D("44000")
    p = client.get("/api/portfolio").json()
    assert p["open_orders"] == [] and p["cash"] == "55956.00" and p["positions"][0]["qty"] == "1"
    assert trader.fill_limits({"BTC": D("40000")}) == []  # filled once only


def test_limit_sell_and_cancel(client: TestClient) -> None:
    signup(client)
    client.post("/api/orders", json={"symbol": "AAPL", "side": "buy", "qty": "10"})
    r = client.post(
        "/api/orders",
        json={"symbol": "AAPL", "side": "sell", "type": "limit", "qty": "10", "limit_price": "250"},
    )
    oid = r.json()["order_id"]
    # Shares held by the open order can't be sold again.
    assert client.post("/api/orders", json={"symbol": "AAPL", "side": "sell", "qty": "1"}).status_code == 400
    assert client.delete(f"/api/orders/{oid}").status_code == 200
    assert client.delete(f"/api/orders/{oid}").status_code == 400
    assert client.post("/api/orders", json={"symbol": "AAPL", "side": "sell", "qty": "10"}).status_code == 200


def test_users_are_isolated(client: TestClient) -> None:
    signup(client, "alice")
    r = client.post(
        "/api/orders",
        json={"symbol": "BTC", "side": "buy", "type": "limit", "qty": "0.1", "limit_price": "1000"},
    )
    oid = r.json()["order_id"]
    client.post("/api/auth/logout")
    signup(client, "mallory")
    assert client.delete(f"/api/orders/{oid}").status_code == 400


def test_leaderboard_history_reset(client: TestClient, hub: PriceHub) -> None:
    signup(client, "alice")
    client.post("/api/orders", json={"symbol": "BTC", "side": "buy", "amount": "50000"})
    client.post("/api/auth/logout")
    signup(client, "bob")
    client.post("/api/orders", json={"symbol": "AAPL", "side": "buy", "amount": "50000"})
    hub.update("BTC", D("60000"), 3000.0)
    leaders = client.get("/api/leaderboard").json()["leaders"]
    assert [x["username"] for x in leaders if not x["is_bot"]] == ["alice", "bob"]
    assert sum(x["is_bot"] for x in leaders) == 21  # bots are listed even before their first trade
    assert len(client.get("/api/history").json()["points"]) >= 2
    client.post("/api/reset")
    p = client.get("/api/portfolio").json()
    assert p["cash"] == "100000" and p["positions"] == []


def test_delete_account(client: TestClient) -> None:
    signup(client)
    assert client.delete("/api/account").status_code == 200
    assert client.get("/api/me").json() == {"username": None}
    assert client.post("/api/auth/login", json={"username": "alice", "password": "correct horse"}).status_code == 400


def test_fx_defaults_to_usd_only(client: TestClient) -> None:
    assert client.get("/api/fx").json()["rates"] == {"USD": 1.0}
    spy = next(a for a in client.get("/api/assets").json()["assets"] if a["symbol"] == "SPY")
    assert spy["etf"] is True
