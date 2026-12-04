import { useEffect, useState } from "react";
import { api, type ClosedOrder, type Portfolio, type Trade } from "../api";
import { AssetIcon, Change, Spinner } from "../components/Bits";
import { EquityChart } from "../components/Charts";
import { money, pct, price, qty, when } from "../format";
import { Link, navigate, useApp, useQuotes } from "../store";

export function PortfolioPage() {
  const { user, setUser, walletVersion, walletChanged, toast, catalog } = useApp();
  const quotes = useQuotes();
  const [p, setP] = useState<Portfolio | null>(null);
  const [trades, setTrades] = useState<Trade[]>([]);
  const [orders, setOrders] = useState<ClosedOrder[]>([]);
  const [points, setPoints] = useState<{ ts: string; equity: string }[]>([]);
  const [tab, setTab] = useState<"trades" | "orders">("trades");

  useEffect(() => {
    if (user === null) navigate("/login");
    if (!user) return;
    const load = () => {
      api
        .portfolio()
        .then(setP)
        .catch(() => undefined);
    };
    load();
    api
      .trades()
      .then((r) => {
        setTrades(r.trades);
        setOrders(r.orders);
      })
      .catch(() => undefined);
    api
      .history()
      .then((r) => setPoints(r.points))
      .catch(() => undefined);
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [user, walletVersion]);

  if (!p) {
    return (
      <div className="card empty">
        <Spinner />
      </div>
    );
  }

  // Revalue holdings with streamed prices between refreshes.
  const positions = p.positions.map((pos) => {
    const live = quotes[pos.symbol];
    const value = live ? Number(pos.qty) * Number(live.p) : Number(pos.value);
    const pnl = value - Number(pos.cost);
    return { ...pos, value, pnl, pnlPct: Number(pos.cost) ? (pnl / Number(pos.cost)) * 100 : 0, live };
  });
  const invested = positions.reduce((s, x) => s + x.value, 0);
  const equity = Number(p.cash) + invested;
  const start = Number(p.starting_cash);
  const ret = ((equity - start) / start) * 100;
  const kind = (s: string) => catalog?.assets.find((a) => a.symbol === s)?.kind ?? "crypto";

  return (
    <div className="portfolio">
      <h1>Your wallet</h1>
      <div className="stats">
        <div className="card stat">
          <span>Total value</span>
          <strong>{money(equity)}</strong>
          <Change value={ret} />
        </div>
        <div className="card stat">
          <span>Cash</span>
          <strong>{money(p.cash)}</strong>
          {Number(p.reserved_cash) > 0 && <em>{money(p.reserved_cash)} held by orders</em>}
        </div>
        <div className="card stat">
          <span>Invested</span>
          <strong>{money(invested)}</strong>
          <em>{positions.length} holdings</em>
        </div>
        <div className="card stat">
          <span>Profit / loss</span>
          <strong className={`chg ${equity >= start ? "up" : "down"}`}>{money(equity - start)}</strong>
          <em>since you started with {money(start)}</em>
        </div>
      </div>

      <div className="card">
        <h2>Value over time</h2>
        {points.length > 1 ? (
          <EquityChart points={points} start={start} />
        ) : (
          <p className="muted">Your chart starts here. Make a trade and check back.</p>
        )}
      </div>

      <div className="card table-card">
        <h2>Holdings</h2>
        {positions.length === 0 ? (
          <p className="empty">
            Nothing yet. <Link to="/">Pick something from the market</Link> and buy it.
          </p>
        ) : (
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th className="num">Quantity</th>
                  <th className="num">Avg. price</th>
                  <th className="num">Price</th>
                  <th className="num">Value</th>
                  <th className="num">P&L</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((x) => (
                  <tr key={x.symbol} className="clickable" onClick={() => navigate(`/asset/${x.symbol}`)}>
                    <td>
                      <div className="asset-cell">
                        <AssetIcon symbol={x.symbol} kind={kind(x.symbol)} />
                        <span className="sym">{x.symbol}</span>
                      </div>
                    </td>
                    <td className="num mono">{qty(x.qty)}</td>
                    <td className="num mono">{price(x.avg_price)}</td>
                    <td className="num mono">{price(x.live?.p ?? x.price)}</td>
                    <td className="num mono">{money(x.value)}</td>
                    <td className={`num mono chg ${x.pnl >= 0 ? "up" : "down"}`}>
                      {money(x.pnl)}
                      <br />
                      <small>{pct(x.pnlPct)}</small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {p.open_orders.length > 0 && (
        <div className="card table-card">
          <h2>Open limit orders</h2>
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Order</th>
                  <th className="num">Quantity</th>
                  <th className="num">Limit</th>
                  <th className="num">Now</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {p.open_orders.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <span className={`side ${o.side}`}>{o.side}</span>{" "}
                      <Link to={`/asset/${o.symbol}`}>{o.symbol}</Link>
                    </td>
                    <td className="num mono">{qty(o.qty)}</td>
                    <td className="num mono">{price(o.limit_price)}</td>
                    <td className="num mono">{price(quotes[o.symbol]?.p)}</td>
                    <td className="num">
                      <button
                        className="ghost small"
                        onClick={async () => {
                          try {
                            await api.cancel(o.id);
                            toast("Order cancelled");
                            walletChanged();
                          } catch (e) {
                            toast((e as Error).message, "err");
                          }
                        }}
                      >
                        Cancel
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card table-card">
        <div className="seg small-seg">
          <button aria-pressed={tab === "trades"} onClick={() => setTab("trades")}>
            Trade history
          </button>
          <button aria-pressed={tab === "orders"} onClick={() => setTab("orders")}>
            Closed orders
          </button>
        </div>
        <div className="scroll-x">
          {tab === "trades" ? (
            trades.length === 0 ? (
              <p className="empty muted">No trades yet.</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Trade</th>
                    <th className="num">Quantity</th>
                    <th className="num">Price</th>
                    <th className="num">Fee</th>
                    <th className="num">Total</th>
                  </tr>
                </thead>
                <tbody>
                  {trades.map((t) => (
                    <tr key={t.id}>
                      <td className="small">{when(t.ts)}</td>
                      <td>
                        <span className={`side ${t.side}`}>{t.side}</span> {t.symbol}{" "}
                        <span className="muted small">{t.type}</span>
                      </td>
                      <td className="num mono">{qty(t.qty)}</td>
                      <td className="num mono">{price(t.price)}</td>
                      <td className="num mono">{money(t.fee)}</td>
                      <td className="num mono">
                        {t.side === "buy" ? "−" : "+"}
                        {money(t.total)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )
          ) : orders.length === 0 ? (
            <p className="empty muted">No filled or cancelled limit orders yet.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Placed</th>
                  <th>Order</th>
                  <th className="num">Quantity</th>
                  <th className="num">Limit</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o) => (
                  <tr key={o.id}>
                    <td className="small">{when(o.created_at)}</td>
                    <td>
                      <span className={`side ${o.side}`}>{o.side}</span> {o.symbol}
                    </td>
                    <td className="num mono">{qty(o.qty)}</td>
                    <td className="num mono">{price(o.limit_price)}</td>
                    <td>{o.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="danger-zone">
        <button
          className="ghost"
          onClick={async () => {
            if (
              !confirm("Start over with a fresh $100,000? Your holdings, orders and history will be wiped.")
            )
              return;
            await api.reset();
            toast("Wallet reset to $100,000", "ok");
            walletChanged();
          }}
        >
          Reset wallet
        </button>
        <button
          className="ghost danger"
          onClick={async () => {
            if (!confirm("Delete your account and all its data? This can't be undone.")) return;
            await api.deleteAccount();
            setUser(null);
            toast("Account deleted");
            navigate("/");
          }}
        >
          Delete account
        </button>
      </div>
    </div>
  );
}
