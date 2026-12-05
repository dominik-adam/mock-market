import { useMemo, useState } from "react";
import type { Asset, Kind } from "../api";
import { AssetIcon, Change, Flash, Spinner } from "../components/Bits";
import { price } from "../format";
import { navigate, useApp, useQuotes } from "../store";

type Filter = "all" | Kind | "etf";

const kindOf = (a: Asset): Kind | "etf" => (a.etf ? "etf" : a.kind);

export function Markets() {
  const { catalog, user } = useApp();
  const quotes = useQuotes();
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");

  const count = (k: Kind | "etf") => (catalog ? catalog.assets.filter((a) => kindOf(a) === k).length : "…");
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (catalog?.assets ?? []).filter(
      (a) =>
        (filter === "all" || kindOf(a) === filter) &&
        (!needle || a.symbol.toLowerCase().includes(needle) || a.name.toLowerCase().includes(needle)),
    );
  }, [catalog, filter, q]);

  return (
    <>
      <section className="hero">
        <h1>
          Trade the real market <span className="grad">with fake money</span>
        </h1>
        <p>
          Live prices for {count("crypto")} cryptocurrencies, {count("stock")} US stocks and {count("etf")}{" "}
          ETFs like the S&amp;P 500. Sign up, get $
          {Number(catalog?.starting_cash ?? 100000).toLocaleString("en-US")} of imaginary cash, and see how
          you'd do.
        </p>
        {user === null && (
          <button className="btn" onClick={() => navigate("/login?signup=1")}>
            Get my $100,000
          </button>
        )}
      </section>

      <div className="toolbar">
        <div className="seg" role="tablist">
          {(["all", "crypto", "stock", "etf"] as const).map((f) => (
            <button key={f} role="tab" aria-selected={filter === f} onClick={() => setFilter(f)}>
              {f === "all" ? "All" : f === "crypto" ? "Crypto" : f === "stock" ? "Stocks" : "ETFs"}
            </button>
          ))}
        </div>
        <input
          className="search"
          placeholder="Search BTC, Apple…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          aria-label="Search assets"
        />
      </div>

      {catalog && !catalog.stocks_enabled && filter !== "crypto" && (
        <p className="note">Stock prices are not configured on this server, so only crypto can be traded.</p>
      )}
      {catalog && catalog.stocks_enabled && !catalog.us_market_open && filter !== "crypto" && (
        <p className="note">
          The US stock market is closed. Stocks show the last price. Market orders fill at that price, and
          limit orders wait for the next live trade.
        </p>
      )}

      <div className="card table-card">
        {!catalog ? (
          <div className="empty">
            <Spinner />
          </div>
        ) : (
          <table className="markets">
            <thead>
              <tr>
                <th>Asset</th>
                <th className="num">Price</th>
                <th className="num">{filter === "stock" || filter === "etf" ? "Day" : "24 h / day"}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => {
                const qt = quotes[a.symbol];
                return (
                  <tr key={a.symbol} onClick={() => navigate(`/asset/${a.symbol}`)} className="clickable">
                    <td>
                      <div className="asset-cell">
                        <AssetIcon symbol={a.symbol} kind={a.kind} />
                        <div>
                          <a href={`/asset/${a.symbol}`} onClick={(e) => e.preventDefault()} className="sym">
                            {a.symbol}
                          </a>
                          <div className="muted small">
                            {a.name}
                            {a.etf && <span className="tag">ETF</span>}
                            {a.kind === "stock" && !a.open && <span className="tag">closed</span>}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="num mono">
                      {qt ? (
                        <Flash value={Number(qt.p)}>{price(qt.p)}</Flash>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="num">
                      <Change value={qt?.chg} />
                    </td>
                  </tr>
                );
              })}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={3} className="empty">
                    Nothing matches "{q}".
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
