import { useEffect, useState } from "react";
import { api, type Portfolio } from "../api";
import { AssetIcon, Change, Flash } from "../components/Bits";
import { INTERVALS, PriceChart } from "../components/Charts";
import { fromUsd, money, parseAmount, pct, price, qty as fmtQty, toDecimal, toUsd } from "../format";
import { Link, navigate, useApp, useQuote } from "../store";

type Side = "buy" | "sell";
type OrderType = "market" | "limit";
type Unit = "usd" | "units";

function TradePanel({ symbol, portfolio }: { symbol: string; portfolio: Portfolio | null }) {
  const { user, toast, walletChanged, catalog, currency } = useApp();
  const quote = useQuote(symbol);
  const [side, setSide] = useState<Side>("buy");
  const [type, setType] = useState<OrderType>("market");
  const [unit, setUnit] = useState<Unit>("usd");
  const [value, setValue] = useState("");
  const [limit, setLimit] = useState("");
  const [busy, setBusy] = useState(false);

  const fee = Number(catalog?.fee_rate ?? "0.001");
  const p = quote ? Number(quote.p) : null;
  const pos = portfolio?.positions.find((x) => x.symbol === symbol);
  const freeQty = pos ? Number(pos.qty) - Number(pos.reserved) : 0;
  const freeCash = portfolio ? Number(portfolio.available_cash) : 0;
  const effUnit: Unit = type === "limit" ? "units" : unit;
  // Cash amounts and limit prices are typed in the display currency; everything below is USD.
  const typed = parseAmount(value);
  const n = typed !== null && effUnit === "usd" ? toUsd(typed) : typed;
  const typedLimit = parseAmount(limit);
  const lp = type === "limit" ? (typedLimit === null ? null : toUsd(typedLimit)) : p;

  // Estimate of what the order does, for the summary line.
  let estQty: number | null = null;
  let estTotal: number | null = null;
  if (n !== null && lp !== null && lp > 0) {
    estQty = effUnit === "usd" ? (side === "buy" ? n / (lp * (1 + fee)) : n / lp) : n;
    const notional = estQty * lp;
    estTotal = side === "buy" ? notional * (1 + fee) : notional * (1 - fee);
  }

  useEffect(() => {
    if (type === "limit" && p !== null && limit === "") setLimit(String(Number(fromUsd(p).toPrecision(8))));
  }, [type, p, limit]);

  useEffect(() => {
    setValue("");
    setLimit("");
  }, [symbol, currency]);

  if (!user) {
    return (
      <div className="card trade">
        <h2>Trade {symbol}</h2>
        <p className="muted">Log in to buy and sell with your imaginary $100,000.</p>
        <button className="btn wide" onClick={() => navigate("/login?signup=1")}>
          Create a free wallet
        </button>
        <p className="small center">
          Already have one? <Link to="/login">Log in</Link>
        </p>
      </div>
    );
  }

  const setFraction = (f: number) => {
    if (side === "buy") {
      setUnit("usd");
      if (type === "limit" && lp)
        setValue(toDecimal(Math.floor(((freeCash * f) / (lp * (1 + fee))) * 1e8) / 1e8));
      else setValue((Math.floor(fromUsd(freeCash) * f * 100) / 100).toFixed(2));
    } else {
      setUnit("units");
      setValue(toDecimal(Math.floor(freeQty * f * 1e8) / 1e8));
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (n === null) return toast("Enter a positive number", "err");
    if (type === "limit" && lp === null) return toast("Enter a limit price", "err");
    setBusy(true);
    try {
      const body =
        type === "limit"
          ? { symbol, side, type, qty: toDecimal(n), limit_price: toDecimal(lp!) }
          : effUnit === "usd"
            ? { symbol, side, type, amount: n.toFixed(2) }
            : { symbol, side, type, qty: toDecimal(n) };
      const r = await api.order(body);
      if (r.status === "filled") {
        toast(
          `${side === "buy" ? "Bought" : "Sold"} ${fmtQty(r.qty!)} ${symbol} at ${price(r.price!)} (${money(r.total!)})`,
          "ok",
        );
      } else {
        toast(`Limit order placed: ${side} ${fmtQty(n)} ${symbol} at ${price(lp!)}`, "ok");
      }
      setValue("");
      walletChanged();
    } catch (err) {
      toast((err as Error).message, "err");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card trade" onSubmit={submit}>
      <div className="seg two">
        <button type="button" aria-pressed={side === "buy"} className="buy" onClick={() => setSide("buy")}>
          Buy
        </button>
        <button type="button" aria-pressed={side === "sell"} className="sell" onClick={() => setSide("sell")}>
          Sell
        </button>
      </div>
      <div className="seg two subtle">
        <button type="button" aria-pressed={type === "market"} onClick={() => setType("market")}>
          Market
        </button>
        <button type="button" aria-pressed={type === "limit"} onClick={() => setType("limit")}>
          Limit
        </button>
      </div>

      {type === "limit" && (
        <label className="field">
          <span>
            {side === "buy" ? "Buy when price drops to" : "Sell when price rises to"} ({currency})
          </span>
          <input inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} />
        </label>
      )}

      <label className="field">
        <span>
          {effUnit === "usd" ? `Amount (${currency})` : `Quantity (${symbol})`}
          {type === "market" && (
            <button
              type="button"
              className="linkish"
              onClick={() => {
                setUnit(unit === "usd" ? "units" : "usd");
                setValue("");
              }}
            >
              switch to {unit === "usd" ? symbol : currency}
            </button>
          )}
        </span>
        <input
          inputMode="decimal"
          placeholder={effUnit === "usd" ? "1,000" : "0.5"}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          autoComplete="off"
        />
      </label>
      <div className="quick">
        {[0.25, 0.5, 1].map((f) => (
          <button type="button" key={f} onClick={() => setFraction(f)}>
            {f === 1 ? "Max" : `${f * 100}%`}
          </button>
        ))}
      </div>

      <dl className="summary">
        <div>
          <dt>{side === "buy" ? "Available cash" : `You can sell`}</dt>
          <dd>{side === "buy" ? money(freeCash) : `${fmtQty(freeQty)} ${symbol}`}</dd>
        </div>
        {estQty !== null && estTotal !== null && (
          <>
            <div>
              <dt>{effUnit === "usd" ? "≈ Quantity" : side === "buy" ? "≈ Cost" : "≈ You receive"}</dt>
              <dd>
                {effUnit === "usd" ? `${fmtQty(Math.floor(estQty * 1e8) / 1e8)} ${symbol}` : money(estTotal)}
              </dd>
            </div>
            <div>
              <dt>Fee ({pct(fee * 100, false)})</dt>
              <dd>{money(estQty * (lp ?? 0) * fee)}</dd>
            </div>
          </>
        )}
      </dl>

      <button className={`btn wide ${side}`} disabled={busy || p === null}>
        {busy
          ? "Placing…"
          : p === null
            ? "Waiting for a price…"
            : `${type === "limit" ? "Place limit " : ""}${side === "buy" ? "Buy" : "Sell"} ${symbol}`}
      </button>
      {currency !== "USD" && (
        <p className="small muted">
          Your wallet is kept in US dollars. Amounts in {currency} are converted at the daily ECB rate.
        </p>
      )}
      {type === "limit" && (
        <p className="small muted">
          The order waits until the live price reaches your limit, then fills at the live price. The{" "}
          {side === "buy" ? "cash" : "coins/shares"} stay reserved until then. You can cancel it in your
          portfolio.
        </p>
      )}
    </form>
  );
}

export function AssetPage({ symbol }: { symbol: string }) {
  const { catalog, user, walletVersion } = useApp();
  const quote = useQuote(symbol);
  const [interval, setIntervalName] = useState("15m");
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const asset = catalog?.assets.find((a) => a.symbol === symbol);

  useEffect(() => {
    if (!user) return setPortfolio(null);
    api
      .portfolio()
      .then(setPortfolio)
      .catch(() => setPortfolio(null));
  }, [user, walletVersion]);

  if (catalog && !asset) {
    return (
      <div className="card empty">
        <h1>Unknown asset {symbol}</h1>
        <Link to="/">Back to markets</Link>
      </div>
    );
  }
  const pos = portfolio?.positions.find((x) => x.symbol === symbol);

  return (
    <div className="asset-page">
      <div className="asset-head">
        <Link to="/" className="back">
          ← Markets
        </Link>
        <div className="asset-title">
          <AssetIcon symbol={symbol} kind={asset?.kind ?? "crypto"} />
          <div>
            <h1>
              {asset?.name ?? symbol} <span className="muted">{symbol}</span>
            </h1>
            <div className="big-price mono">
              {quote ? <Flash value={Number(quote.p)}>{price(quote.p)}</Flash> : "—"}{" "}
              <Change value={quote?.chg} />
              <span className="muted small">
                {asset?.kind === "crypto" ? " 24 h" : " today"}
                {asset?.kind === "stock" && !asset.open && <span className="tag">market closed</span>}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="asset-grid">
        <div className="card">
          <div className="seg small-seg">
            {INTERVALS.map((i) => (
              <button key={i} aria-pressed={interval === i} onClick={() => setIntervalName(i)}>
                {i}
              </button>
            ))}
          </div>
          <PriceChart symbol={symbol} interval={interval} />
          {pos && (
            <div className="position-strip">
              <div>
                <span className="muted small">You own</span>
                <strong>
                  {fmtQty(pos.qty)} {symbol}
                </strong>
              </div>
              <div>
                <span className="muted small">Value</span>
                <strong>{money(pos.value)}</strong>
              </div>
              <div>
                <span className="muted small">Avg. price</span>
                <strong>{price(pos.avg_price)}</strong>
              </div>
              <div>
                <span className="muted small">P&L</span>
                <strong className={`chg ${Number(pos.pnl) >= 0 ? "up" : "down"}`}>
                  {money(pos.pnl)} ({pct(pos.pnl_pct)})
                </strong>
              </div>
            </div>
          )}
        </div>
        <TradePanel symbol={symbol} portfolio={portfolio} />
      </div>
    </div>
  );
}
