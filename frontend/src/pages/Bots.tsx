import { useEffect, useState } from "react";
import { api, type BotSummary } from "../api";
import { BotAvatar } from "../components/BotAvatar";
import { Change, Spinner } from "../components/Bits";
import { money } from "../format";
import { navigate } from "../store";

type Sort = "return" | "name" | "style";

export function Bots() {
  const [bots, setBots] = useState<BotSummary[] | null>(null);
  const [stockHistory, setStockHistory] = useState(true);
  const [sort, setSort] = useState<Sort>("return");

  useEffect(() => {
    const load = () =>
      api
        .bots()
        .then((r) => {
          setBots(r.bots);
          setStockHistory(r.stock_history);
        })
        .catch(() => setBots([]));
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);

  const sorted = [...(bots ?? [])].sort((a, b) =>
    sort === "return"
      ? b.return_pct - a.return_pct
      : sort === "name"
        ? a.name.localeCompare(b.name)
        : a.style.localeCompare(b.style) || b.return_pct - a.return_pct,
  );

  return (
    <div>
      <h1>Trading bots</h1>
      <p className="muted lead">
        21 bots trade here around the clock with their own $100,000, by the same rules and fees as you. Each
        follows a strategy from published trading research, from buy-and-hold to trend following, mean
        reversion and risk parity. And then there's Peanut. Click a bot to see its strategy, holdings and
        every trade with the reason it made it.
      </p>
      {!stockHistory && (
        <p className="notice">
          Bots that need daily stock history are still waiting for it; crypto bots are already trading.
        </p>
      )}
      <div className="seg small-seg">
        {(["return", "style", "name"] as const).map((s) => (
          <button key={s} aria-pressed={sort === s} onClick={() => setSort(s)}>
            {s === "return" ? "Best return" : s === "style" ? "By style" : "A-Z"}
          </button>
        ))}
      </div>
      {bots === null ? (
        <div className="card empty">
          <Spinner />
        </div>
      ) : (
        <div className="bot-grid">
          {sorted.map((b) => (
            <button
              key={b.key}
              className="card bot-card"
              style={{ borderTopColor: b.color }}
              onClick={() => navigate(`/bots/${b.key}`)}
            >
              <div className="bot-head">
                <BotAvatar bot={b} />
                <div>
                  <strong>{b.name}</strong>
                  <span className="tag" style={{ color: b.color, borderColor: `${b.color}88` }}>
                    {b.style}
                  </span>
                </div>
                <div className="bot-ret">
                  <Change value={b.return_pct} />
                  <small className="muted">{money(b.equity)}</small>
                </div>
              </div>
              <p className="tagline">{b.tagline}</p>
              <div className="alloc" aria-label="Allocation">
                {b.holdings.map((h) => (
                  <span
                    key={h.symbol}
                    style={{ width: `${h.pct}%`, background: b.color }}
                    title={`${h.symbol} ${h.pct.toFixed(0)}%`}
                  />
                ))}
              </div>
              <p className="small muted holdings-line">
                {b.holdings.length
                  ? b.holdings.map((h) => `${h.symbol} ${h.pct.toFixed(0)}%`).join(" · ") +
                    ` · cash ${b.cash_pct.toFixed(0)}%`
                  : "All cash"}{" "}
                · {b.trades} trades
              </p>
              {b.status && <p className="status small">{b.status}</p>}
            </button>
          ))}
        </div>
      )}
      <p className="muted small">
        Past results of these simulated strategies say nothing certain about the future. Not investment
        advice.
      </p>
    </div>
  );
}
