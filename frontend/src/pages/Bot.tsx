import { useEffect, useState } from "react";
import { api, type BotDetail } from "../api";
import { BotAvatar, BotTag } from "../components/BotAvatar";
import { AssetIcon, Change, Spinner } from "../components/Bits";
import { EquityChart } from "../components/Charts";
import { money, pct, price, qty, when } from "../format";
import { Link, navigate, useApp, useQuotes } from "../store";

function every(s: number): string {
  return s >= 3600 ? `every ${s / 3600} h` : `every ${s / 60} min`;
}

export function BotPage({ botKey }: { botKey: string }) {
  const { catalog } = useApp();
  const quotes = useQuotes();
  const [bot, setBot] = useState<BotDetail | null | undefined>(undefined);

  useEffect(() => {
    const load = () =>
      api
        .bot(botKey)
        .then(setBot)
        .catch(() => setBot(null));
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, [botKey]);

  if (bot === undefined)
    return (
      <div className="card empty">
        <Spinner />
      </div>
    );
  if (bot === null)
    return (
      <div className="card empty">
        <h1>No such bot</h1>
        <Link to="/bots">All bots</Link>
      </div>
    );

  const p = bot.portfolio;
  const positions = p.positions
    .map((pos) => {
      const live = quotes[pos.symbol];
      const value = live ? Number(pos.qty) * Number(live.p) : Number(pos.value);
      const pnl = value - Number(pos.cost);
      return { ...pos, value, pnl, pnlPct: Number(pos.cost) ? (pnl / Number(pos.cost)) * 100 : 0, live };
    })
    .sort((a, b) => b.value - a.value);
  const equity = Number(p.cash) + positions.reduce((s, x) => s + x.value, 0);
  const start = Number(p.starting_cash);
  const kind = (s: string) => catalog?.assets.find((a) => a.symbol === s)?.kind ?? "crypto";

  return (
    <div className="portfolio bot-page" style={{ ["--bot" as string]: bot.color }}>
      <Link to="/bots" className="muted small">
        ← All bots
      </Link>
      <div className="bot-hero card">
        <BotAvatar bot={bot} size={64} />
        <div>
          <h1>
            {bot.name} <BotTag />
          </h1>
          <span className="tag" style={{ color: bot.color, borderColor: `${bot.color}88` }}>
            {bot.style}
          </span>{" "}
          <span className="muted small">
            runs {every(bot.every_s)}
            {bot.last_run ? `, last ${when(bot.last_run)}` : ""}
          </span>
          <p className="lead">{bot.tagline}</p>
        </div>
      </div>

      {bot.status && (
        <div className="card thinking">
          <span className="muted small">Latest thinking</span>
          <p>{bot.status}</p>
        </div>
      )}

      <div className="stats">
        <div className="card stat">
          <span>Total value</span>
          <strong>{money(equity)}</strong>
          <Change value={((equity - start) / start) * 100} />
        </div>
        <div className="card stat">
          <span>Cash</span>
          <strong>{money(p.cash)}</strong>
          <em>{pct((Number(p.cash) / equity) * 100, false)} of the wallet</em>
        </div>
        <div className="card stat">
          <span>Profit / loss</span>
          <strong className={`chg ${equity >= start ? "up" : "down"}`}>{money(equity - start)}</strong>
          <em>since starting with {money(start)}</em>
        </div>
        <div className="card stat">
          <span>Trades</span>
          <strong>{bot.trades.length}</strong>
          <em>{money(bot.trades.reduce((s, t) => s + Number(t.fee), 0))} paid in fees</em>
        </div>
      </div>

      <div className="strategy-grid">
        <div className="card">
          <h2>The strategy</h2>
          <ol className="rules">
            {bot.rules.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ol>
          {bot.universe.length > 0 && (
            <p className="small">
              <span className="muted">Trades: </span>
              {bot.universe.map((s, i) => (
                <span key={s}>
                  {i > 0 && ", "}
                  <Link to={`/asset/${s}`}>{s}</Link>
                </span>
              ))}
            </p>
          )}
        </div>
        <div className="card">
          <h2>Why it should work</h2>
          <p>{bot.why}</p>
          <h2>What can go wrong</h2>
          <p>{bot.risks}</p>
          <p className="small muted">Based on: {bot.source}</p>
        </div>
      </div>

      <div className="card">
        <h2>Value over time</h2>
        {bot.history.length > 1 ? (
          <EquityChart points={bot.history} start={start} />
        ) : (
          <p className="muted">The chart fills in as the bot trades.</p>
        )}
      </div>

      <div className="card table-card">
        <h2>Holdings</h2>
        {positions.length === 0 ? (
          <p className="empty muted">All in cash right now.</p>
        ) : (
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th className="num">Quantity</th>
                  <th className="num">Avg. price</th>
                  <th className="num">Value</th>
                  <th className="num">Weight</th>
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
                    <td className="num mono">{money(x.value)}</td>
                    <td className="num mono">{pct((x.value / equity) * 100, false)}</td>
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
                </tr>
              </thead>
              <tbody>
                {p.open_orders.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <span className={`side ${o.side}`}>{o.side}</span> {o.symbol}
                    </td>
                    <td className="num mono">{qty(o.qty)}</td>
                    <td className="num mono">{price(o.limit_price)}</td>
                    <td className="num mono">{price(quotes[o.symbol]?.p)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="card table-card">
        <h2>Trade log</h2>
        {bot.trades.length === 0 ? (
          <p className="empty muted">No trades yet. The bot is waiting for its signal.</p>
        ) : (
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>When</th>
                  <th>Trade</th>
                  <th>Why</th>
                  <th className="num">Quantity</th>
                  <th className="num">Price</th>
                  <th className="num">Total</th>
                </tr>
              </thead>
              <tbody>
                {bot.trades.map((t) => (
                  <tr key={t.id}>
                    <td className="small">{when(t.ts)}</td>
                    <td>
                      <span className={`side ${t.side}`}>{t.side}</span> {t.symbol}{" "}
                      <span className="muted small">{t.type}</span>
                    </td>
                    <td className="small reason">{t.note ?? ""}</td>
                    <td className="num mono">{qty(t.qty)}</td>
                    <td className="num mono">{price(t.price)}</td>
                    <td className="num mono">
                      {t.side === "buy" ? "−" : "+"}
                      {money(t.total)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <p className="muted small">
        A simulated strategy trading imaginary money. Its results don't predict the future and aren't
        investment advice.
      </p>
    </div>
  );
}
