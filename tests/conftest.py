from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mock_market.app import CSRF_VALUE, create_app
from mock_market.config import Settings
from mock_market.pricehub import PriceHub


def make_settings(tmp: Path) -> Settings:
    return Settings(
        data_dir=tmp,
        finnhub_api_key="",
        starting_cash=Decimal("100000"),
        fee_rate=Decimal("0.001"),
        cookie_secure=False,
        feeds_enabled=False,
        static_dir=None,
        snapshot_every_s=3600,
    )


@pytest.fixture
def hub() -> PriceHub:
    h = PriceHub()
    h.update("BTC", Decimal("50000"), 1000.0, ref=Decimal("49000"))
    h.update("AAPL", Decimal("200"), 1000.0, ref=Decimal("190"))
    return h


@pytest.fixture
def client(tmp_path: Path, hub: PriceHub) -> Iterator[TestClient]:
    app = create_app(make_settings(tmp_path), hub)
    with TestClient(app, headers={"X-Requested-With": CSRF_VALUE}) as c:
        yield c


def signup(c: TestClient, name: str = "alice", pw: str = "correct horse") -> None:
    r = c.post("/api/auth/signup", json={"username": name, "password": pw})
    assert r.status_code == 200, r.text
