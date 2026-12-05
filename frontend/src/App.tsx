import { useEffect, useState } from "react";
import { api } from "./api";
import { money } from "./format";
import { AssetPage } from "./pages/Asset";
import { BotPage } from "./pages/Bot";
import { Bots } from "./pages/Bots";
import { Leaderboard } from "./pages/Leaderboard";
import { Login } from "./pages/Login";
import { Markets } from "./pages/Markets";
import { PortfolioPage } from "./pages/Portfolio";
import { Link, navigate, useApp, useConnected, usePath } from "./store";

function Route({ path }: { path: string }) {
  if (path === "/" || path === "") return <Markets />;
  if (path.startsWith("/asset/"))
    return <AssetPage symbol={decodeURIComponent(path.slice(7)).toUpperCase()} />;
  if (path === "/portfolio") return <PortfolioPage />;
  if (path === "/leaderboard") return <Leaderboard />;
  if (path === "/bots") return <Bots />;
  if (path.startsWith("/bots/")) return <BotPage botKey={decodeURIComponent(path.slice(6))} />;
  if (path === "/login") return <Login />;
  return (
    <div className="card empty">
      <h1>Page not found</h1>
      <Link to="/">Back to markets</Link>
    </div>
  );
}

function EquityPill() {
  const { user, walletVersion } = useApp();
  const [equity, setEquity] = useState<string | null>(null);
  useEffect(() => {
    if (!user) return;
    api
      .portfolio()
      .then((p) => setEquity(p.equity))
      .catch(() => setEquity(null));
    const t = setInterval(() => {
      api
        .portfolio()
        .then((p) => setEquity(p.equity))
        .catch(() => undefined);
    }, 15000);
    return () => clearInterval(t);
  }, [user, walletVersion]);
  if (!user || equity === null) return null;
  return (
    <Link to="/portfolio" className="pill equity">
      {money(equity)}
    </Link>
  );
}

export function App() {
  const path = usePath();
  const { user, setUser, toasts, toast, currency, fx, setCurrency } = useApp();
  const connected = useConnected();
  const nav = (to: string, label: string) => (
    <Link
      to={to}
      className={
        path === to ||
        (to === "/" && path.startsWith("/asset")) ||
        (to === "/bots" && path.startsWith("/bots/"))
          ? "active"
          : ""
      }
    >
      {label}
    </Link>
  );

  return (
    <>
      <div className="mesh" aria-hidden />
      <header className="top">
        <Link to="/" className="brand">
          <img src="/favicon.svg" alt="" width={28} height={28} />
          <span>mock-market</span>
        </Link>
        <nav>
          {nav("/", "Markets")}
          {nav("/portfolio", "Portfolio")}
          {nav("/bots", "Bots")}
          {nav("/leaderboard", "Leaderboard")}
        </nav>
        <div className="right">
          {fx && Object.keys(fx.rates).length > 1 && (
            <select
              className="currency"
              value={currency}
              onChange={(e) => setCurrency(e.target.value)}
              aria-label="Display currency"
              title={`Prices shown in ${currency}. Wallets are kept in USD; rates from the ECB (${fx.date}).`}
            >
              {Object.keys(fx.rates).map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          )}
          <span
            className={`live ${connected ? "on" : ""}`}
            title={connected ? "Live prices connected" : "Reconnecting…"}
          >
            {connected ? "LIVE" : "…"}
          </span>
          <EquityPill />
          {user ? (
            <button
              className="ghost"
              onClick={async () => {
                await api.logout().catch(() => undefined);
                setUser(null);
                toast("Logged out");
                navigate("/");
              }}
            >
              Log out <span className="muted">({user})</span>
            </button>
          ) : user === null ? (
            <Link to="/login" className="btn small">
              Log in
            </Link>
          ) : null}
        </div>
      </header>
      <main>
        <Route path={path} />
      </main>
      <footer>
        Imaginary money only. Prices: crypto from Binance, US stocks from Finnhub. Not investment advice.{" "}
        <a href="https://github.com/dominik-adam/mock-market">Source code</a>
      </footer>
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.tone}`}>
            {t.text}
          </div>
        ))}
      </div>
    </>
  );
}
