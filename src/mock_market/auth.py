"""Accounts: username + password (argon2id), server-side sessions. No email or other PII is stored."""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from datetime import timedelta
from decimal import Decimal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .db import Database, iso, now, parse_iso

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
SESSION_DAYS = 30
COOKIE = "mm_session"

# Lighter than the argon2 defaults: the container has 256 MB and nothing here is worth real money.
_ph = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
# Verified against when the username doesn't exist, so timing doesn't reveal which usernames exist.
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(16))


class AuthError(ValueError):
    pass


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def validate(username: str, password: str) -> None:
    if not USERNAME_RE.fullmatch(username):
        raise AuthError("Username: 3-20 letters, digits or _")
    if not 8 <= len(password) <= 128:
        raise AuthError("Password: 8-128 characters")


class Accounts:
    def __init__(self, db: Database, starting_cash: Decimal) -> None:
        self.db = db
        self.starting_cash = starting_cash

    def signup(self, username: str, password: str) -> tuple[int, str]:
        validate(username, password)
        pw_hash = _ph.hash(password)
        stamp = iso(now())
        with self.db.write() as conn:
            try:
                cur = conn.execute(
                    "INSERT INTO users(username, pw_hash, cash, created_at, reset_at) VALUES (?, ?, ?, ?, ?)",
                    (username, pw_hash, str(self.starting_cash), stamp, stamp),
                )
            except sqlite3.IntegrityError:
                raise AuthError("That username is taken") from None
            assert cur.lastrowid is not None
            uid = cur.lastrowid
            conn.execute(
                "INSERT INTO snapshots(user_id, ts, equity) VALUES (?, ?, ?)",
                (uid, stamp, str(self.starting_cash)),
            )
            return uid, self._new_session(conn, uid)

    def login(self, username: str, password: str) -> tuple[int, str]:
        with self.db.read() as conn:
            row = conn.execute("SELECT id, pw_hash FROM users WHERE username = ?", (username,)).fetchone()
        try:
            _ph.verify(row["pw_hash"] if row else _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            raise AuthError("Wrong username or password") from None
        if row is None:
            raise AuthError("Wrong username or password")
        with self.db.write() as conn:
            conn.execute("DELETE FROM sessions WHERE expires_at < ?", (iso(now()),))
            return row["id"], self._new_session(conn, row["id"])

    @staticmethod
    def _new_session(conn: sqlite3.Connection, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (_token_hash(token), user_id, iso(now() + timedelta(days=SESSION_DAYS))),
        )
        return token

    def user_for(self, token: str | None) -> tuple[int, str] | None:
        if not token or len(token) > 100:
            return None
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT u.id, u.username, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = ?",
                (_token_hash(token),),
            ).fetchone()
        if row is None or parse_iso(row["expires_at"]) < now():
            return None
        return row["id"], row["username"]

    def logout(self, token: str | None) -> None:
        if token:
            with self.db.write() as conn:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))

    def delete_account(self, user_id: int) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
