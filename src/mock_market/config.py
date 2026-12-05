"""Settings from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    finnhub_api_key: str
    starting_cash: Decimal
    fee_rate: Decimal
    cookie_secure: bool
    feeds_enabled: bool
    static_dir: Path | None
    snapshot_every_s: int
    tiingo_api_key: str = ""
    bots_enabled: bool = True

    @classmethod
    def from_env(cls) -> Settings:
        static = os.environ.get("MM_STATIC_DIR", "")
        return cls(
            data_dir=Path(os.environ.get("MM_DATA_DIR", "data")),
            finnhub_api_key=os.environ.get("FINNHUB_API_KEY", "").strip(),
            starting_cash=Decimal(os.environ.get("MM_STARTING_CASH", "100000")),
            fee_rate=Decimal(os.environ.get("MM_FEE_RATE", "0.001")),
            cookie_secure=_bool("MM_COOKIE_SECURE", True),
            feeds_enabled=_bool("MM_FEEDS", True),
            static_dir=Path(static) if static else None,
            snapshot_every_s=int(os.environ.get("MM_SNAPSHOT_EVERY_S", "900")),
            tiingo_api_key=os.environ.get("TIINGO_API_KEY", "").strip(),
            bots_enabled=_bool("MM_BOTS", True),
        )
