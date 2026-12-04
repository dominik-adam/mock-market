"""SQLite storage. Money and quantities are stored as TEXT decimals and never as floats.

Writes take ``BEGIN IMMEDIATE`` so two concurrent orders from one user can't both spend the same
cash. A consistent copy (``snapshot.db``) is written periodically with SQLite's backup API, so the
nightly volume backup always contains a usable database.
"""

from __future__ import annotations

import os
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,
    username    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pw_hash     TEXT NOT NULL,
    cash        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    reset_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    qty         TEXT NOT NULL,
    cost        TEXT NOT NULL,          -- total cost basis incl. fees, in USD
    PRIMARY KEY (user_id, symbol)
);
CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    qty         TEXT NOT NULL,
    limit_price TEXT NOT NULL,
    reserved    TEXT NOT NULL,          -- USD held for a buy, quantity held for a sell
    status      TEXT NOT NULL CHECK (status IN ('open', 'filled', 'cancelled')),
    created_at  TEXT NOT NULL,
    closed_at   TEXT
);
CREATE INDEX IF NOT EXISTS orders_open ON orders(status, symbol);
CREATE INDEX IF NOT EXISTS orders_user ON orders(user_id, status);
CREATE TABLE IF NOT EXISTS trades (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL,
    qty         TEXT NOT NULL,
    price       TEXT NOT NULL,
    fee         TEXT NOT NULL,
    total       TEXT NOT NULL,          -- cash out (buy) or in (sell), fee included
    order_id    INTEGER,
    ts          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS trades_user ON trades(user_id, id);
CREATE TABLE IF NOT EXISTS snapshots (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    equity      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshots_user ON snapshots(user_id, ts);
CREATE TABLE IF NOT EXISTS bars (
    symbol      TEXT NOT NULL,
    t           INTEGER NOT NULL,       -- minute start, unix seconds
    o REAL NOT NULL, h REAL NOT NULL, l REAL NOT NULL, c REAL NOT NULL,
    PRIMARY KEY (symbol, t)
);
"""


def now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


class Database:
    def __init__(self, path: Path, snapshot_path: Path | None = None) -> None:
        self.path = path
        self.snapshot_path = snapshot_path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    def snapshot(self) -> None:
        if self.snapshot_path is None:
            return
        tmp = self.snapshot_path.with_name(f".{self.snapshot_path.name}.{os.getpid()}.{secrets.token_hex(4)}")
        src = sqlite3.connect(self.path, timeout=15)
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        os.replace(tmp, self.snapshot_path)
