"""HTTP API, live price stream (SSE) and the built frontend."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .assets import ASSETS, BY_SYMBOL, is_open, us_market_open
from .auth import COOKIE, SESSION_DAYS, Accounts, AuthError
from .bots.engine import BotEngine
from .bots.strategies import BY_KEY as BOTS_BY_KEY
from .charts import INTERVALS, rollup
from .config import Settings
from .db import Database, now
from .feeds import binance, finnhub
from .fx import Fx
from .ledger import TradeError, qstr
from .marketdata import MarketData
from .pricehub import PriceHub
from .ratelimit import SlidingWindow
from .trading import Trader

log = logging.getLogger("mock_market")

CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "mock-market"
MAX_STREAMS = 1000

Big = Annotated[Decimal, Field(gt=0, le=Decimal("1e12"), max_digits=30, decimal_places=8)]


class Credentials(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=200)


class OrderIn(BaseModel):
    symbol: str = Field(max_length=10)
    side: Literal["buy", "sell"]
    type: Literal["market", "limit"] = "market"
    qty: Big | None = None
    amount: Big | None = None
    limit_price: Big | None = None


class Services:
    def __init__(self, settings: Settings, hub: PriceHub | None = None) -> None:
        self.settings = settings
        self.db = Database(settings.data_dir / "market.db", settings.data_dir / "snapshot.db")
        self.hub = hub or PriceHub(self.db)
        self.hub.db = self.db
        self.accounts = Accounts(self.db, settings.starting_cash)
        self.trader = Trader(self.db, self.hub.price, settings.starting_cash, settings.fee_rate)
        self.user_streams: dict[int, set[asyncio.Queue[str]]] = defaultdict(set)
        self.signup_ip = SlidingWindow(5, 3600)
        self.signup_all = SlidingWindow(300, 3600)
        self.login_ip = SlidingWindow(20, 900)
        self.orders_user = SlidingWindow(60, 60)
        self.client: httpx.AsyncClient | None = None
        self.klines: binance.Klines | None = None
        self.fx = Fx()
        self.data = MarketData(self.db, settings.tiingo_api_key)
        self.bots = BotEngine(self.db, self.trader, self.hub, self.data)
        self.bots.seed()
        self.started = time.time()

    async def on_live(self, prices: dict[str, Decimal]) -> None:
        for f in await asyncio.to_thread(self.trader.fill_limits, prices):
            frame = (
                "event: fill\ndata: "
                + json.dumps(
                    {
                        "order_id": f.order_id,
                        "symbol": f.symbol,
                        "side": f.fill.side,
                        "qty": qstr(f.fill.qty),
                        "price": str(f.fill.price),
                    }
                )
                + "\n\n"
            )
            for q in list(self.user_streams.get(f.user_id, ())):
                with contextlib.suppress(asyncio.QueueFull):
                    q.put_nowait(frame)


def current_user(request: Request) -> tuple[int, str] | None:
    svc: Services = request.app.state.svc
    return svc.accounts.user_for(request.cookies.get(COOKIE))


def require_user(request: Request) -> tuple[int, str]:
    u = current_user(request)
    if u is None:
        raise HTTPException(401, "Log in first")
    return u


User = Annotated[tuple[int, str], Depends(require_user)]


async def _every(seconds: float, fn: Callable[[], Any], name: str) -> None:
    while True:
        await asyncio.sleep(seconds)
        try:
            await asyncio.to_thread(fn)
        except Exception:
            log.exception("%s failed", name)


def create_app(settings: Settings | None = None, hub: PriceHub | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    svc = Services(settings, hub)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        svc.hub.seed_from_db()
        svc.client = httpx.AsyncClient(timeout=10, headers={"User-Agent": "mock-market (paper trading demo)"})
        svc.klines = binance.Klines(svc.client)
        tasks: list[asyncio.Task[None]] = [
            asyncio.create_task(svc.hub.run(svc.on_live)),
            asyncio.create_task(_every(settings.snapshot_every_s, svc.trader.snapshot_all, "equity snapshot")),
            asyncio.create_task(_every(600, svc.db.snapshot, "db snapshot")),
        ]
        if settings.feeds_enabled:
            tasks.append(asyncio.create_task(binance.run_ws(svc.hub)))
            tasks.append(asyncio.create_task(svc.fx.run(svc.client)))
            if settings.finnhub_api_key:
                tasks.append(asyncio.create_task(finnhub.run_ws(svc.hub, settings.finnhub_api_key)))
                tasks.append(asyncio.create_task(finnhub.refresh_quotes(svc.hub, svc.client, settings.finnhub_api_key)))
            else:
                log.warning("FINNHUB_API_KEY not set: stocks have no prices (crypto only)")
            tasks.append(asyncio.create_task(svc.data.run_tiingo(svc.client)))
            if settings.bots_enabled:
                tasks.append(asyncio.create_task(svc.bots.run(svc.client)))
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await svc.client.aclose()
            svc.hub.flush_bars(include_open=True)
            svc.db.snapshot()

    app = FastAPI(title="mock-market", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc = svc

    @app.middleware("http")
    async def csrf(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and request.url.path.startswith("/api/")
            and request.headers.get(CSRF_HEADER) != CSRF_VALUE
        ):
            return JSONResponse({"detail": "Missing X-Requested-With header"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(TradeError)
    async def trade_error(_: Request, e: TradeError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, e: AuthError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    def ip(request: Request) -> str:
        return request.client.host if request.client else "unknown"

    def set_session(resp: Response, token: str) -> None:
        resp.set_cookie(
            COOKIE,
            token,
            max_age=SESSION_DAYS * 86400,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/",
        )

    # --- meta ------------------------------------------------------------------------------------------
    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "prices": len(svc.hub.quotes),
            "streams": svc.hub.subscribers,
            "uptime_s": int(time.time() - svc.started),
        }

    @app.get("/api/assets")
    def assets() -> dict[str, Any]:
        t = now()
        quotes = svc.hub.snapshot()
        return {
            "us_market_open": us_market_open(t),
            "stocks_enabled": bool(settings.finnhub_api_key) or not settings.feeds_enabled,
            "fee_rate": str(settings.fee_rate),
            "starting_cash": str(settings.starting_cash),
            "assets": [
                {
                    "symbol": a.symbol,
                    "name": a.name,
                    "kind": a.kind,
                    "etf": a.etf,
                    "open": is_open(a, t),
                    "quote": quotes.get(a.symbol),
                }
                for a in ASSETS
            ],
        }

    @app.get("/api/fx")
    def fx() -> dict[str, Any]:
        return svc.fx.to_json()

    @app.get("/api/stream")
    async def stream(request: Request) -> StreamingResponse:
        if svc.hub.subscribers >= MAX_STREAMS:
            raise HTTPException(503, "Too many live connections, try again later")
        user = current_user(request)
        q = svc.hub.subscribe()
        if user:
            svc.user_streams[user[0]].add(q)
        first = "retry: 3000\nevent: prices\ndata: " + json.dumps(svc.hub.snapshot(), separators=(",", ":")) + "\n\n"

        async def gen() -> AsyncIterator[str]:
            try:
                yield first
                while True:
                    try:
                        yield await asyncio.wait_for(q.get(), timeout=15)
                    except TimeoutError:
                        if await request.is_disconnected():
                            break
                        yield ": ping\n\n"
            finally:
                svc.hub.unsubscribe(q)
                if user:
                    svc.user_streams[user[0]].discard(q)
                    if not svc.user_streams[user[0]]:
                        svc.user_streams.pop(user[0], None)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/candles/{symbol}")
    async def candles(symbol: str, interval: str = Query("15m")) -> dict[str, Any]:
        asset = BY_SYMBOL.get(symbol.upper())
        if asset is None or interval not in INTERVALS:
            raise HTTPException(404, "Unknown symbol or interval")
        if asset.kind == "crypto":
            assert svc.klines is not None
            try:
                rows = await svc.klines.get(asset, interval)
            except httpx.HTTPError as e:
                log.warning("klines %s: %s", asset.symbol, type(e).__name__)
                raise HTTPException(502, "Chart data is unavailable right now") from None
            return {"symbol": asset.symbol, "interval": interval, "candles": rows, "source": "binance"}
        seconds, back = INTERVALS[interval]
        bars = await asyncio.to_thread(svc.hub.bars, asset.symbol, int(time.time()) - back)
        return {
            "symbol": asset.symbol,
            "interval": interval,
            "source": "recorded",
            "candles": [list(b) for b in rollup(bars, seconds)],
        }

    # --- auth ------------------------------------------------------------------------------------------
    @app.post("/api/auth/signup")
    def signup(body: Credentials, request: Request, response: Response) -> dict[str, Any]:
        if not (svc.signup_ip.hit(ip(request)) and svc.signup_all.hit("*")):
            raise HTTPException(429, "Too many sign-ups, try again later")
        _, token = svc.accounts.signup(body.username, body.password)
        set_session(response, token)
        return {"username": body.username}

    @app.post("/api/auth/login")
    def login(body: Credentials, request: Request, response: Response) -> dict[str, Any]:
        if not svc.login_ip.hit(ip(request)):
            raise HTTPException(429, "Too many attempts, try again in a few minutes")
        _, token = svc.accounts.login(body.username, body.password)
        set_session(response, token)
        user = svc.accounts.user_for(token)
        return {"username": user[1] if user else body.username}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response) -> dict[str, bool]:
        svc.accounts.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/me")
    def me(request: Request) -> dict[str, Any]:
        u = current_user(request)
        return {"username": u[1] if u else None}

    @app.delete("/api/account")
    def delete_account(user: User, response: Response) -> dict[str, bool]:
        svc.accounts.delete_account(user[0])
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    # --- wallet ----------------------------------------------------------------------------------------
    @app.get("/api/portfolio")
    def portfolio(user: User) -> dict[str, Any]:
        return {"username": user[1], **svc.trader.portfolio(user[0])}

    @app.get("/api/trades")
    def trades(user: User) -> dict[str, Any]:
        return {"trades": svc.trader.trades(user[0]), "orders": svc.trader.orders_history(user[0])}

    @app.get("/api/history")
    def history(user: User) -> dict[str, Any]:
        return {"points": svc.trader.history(user[0])}

    @app.post("/api/orders")
    def place_order(body: OrderIn, user: User) -> dict[str, Any]:
        if not svc.orders_user.hit(str(user[0])):
            raise HTTPException(429, "Slow down: at most 60 orders a minute")
        if body.type == "market":
            fill = svc.trader.market_order(user[0], body.symbol, body.side, qty=body.qty, amount=body.amount)
            return {
                "status": "filled",
                "symbol": body.symbol.upper(),
                "side": fill.side,
                "qty": qstr(fill.qty),
                "price": str(fill.price),
                "fee": str(fill.fee),
                "total": str(fill.total),
            }
        if body.qty is None or body.limit_price is None:
            raise TradeError("A limit order needs a quantity and a limit price")
        oid = svc.trader.place_limit(user[0], body.symbol, body.side, body.qty, body.limit_price)
        return {"status": "open", "order_id": oid}

    @app.delete("/api/orders/{order_id}")
    def cancel_order(order_id: int, user: User) -> dict[str, bool]:
        svc.trader.cancel(user[0], order_id)
        return {"ok": True}

    @app.post("/api/reset")
    def reset(user: User) -> dict[str, bool]:
        svc.trader.reset(user[0])
        return {"ok": True}

    @app.get("/api/leaderboard")
    def leaderboard() -> dict[str, Any]:
        leaders = []
        for row in svc.trader.leaderboard():
            key = svc.bots.key_for(row["username"]) if row["is_bot"] else None
            bot = svc.bots.meta(BOTS_BY_KEY[key]) if key else None
            leaders.append({**row, "bot": bot})
        return {"leaders": leaders}

    # --- bots (public) ---------------------------------------------------------------------------------
    @app.get("/api/bots")
    def bots() -> dict[str, Any]:
        return {"bots": svc.bots.summaries(), "stock_history": svc.data.has_stock_history()}

    @app.get("/api/bots/{key}")
    def bot(key: str) -> dict[str, Any]:
        d = svc.bots.detail(key)
        if d is None:
            raise HTTPException(404, "No such bot")
        return d

    # --- frontend --------------------------------------------------------------------------------------
    static = settings.static_dir
    if static is not None and (static / "index.html").is_file():
        root = static.resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(404)
            candidate = (root / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(root):
                immutable = path.startswith("assets/")
                return FileResponse(
                    candidate,
                    headers={
                        "Cache-Control": "public, max-age=31536000, immutable" if immutable else "public, max-age=300"
                    },
                )
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def static_dir_default() -> Path | None:
    p = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    return p if p.is_dir() else None
