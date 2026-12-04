import { useEffect, useState } from "react";
import { api, type Leader } from "../api";
import { Change, Spinner } from "../components/Bits";
import { money } from "../format";
import { useApp } from "../store";

export function Leaderboard() {
  const { user } = useApp();
  const [leaders, setLeaders] = useState<Leader[] | null>(null);

  useEffect(() => {
    const load = () =>
      api
        .leaderboard()
        .then((r) => setLeaders(r.leaders))
        .catch(() => setLeaders([]));
    load();
    const t = setInterval(load, 60000);
    return () => clearInterval(t);
  }, []);

  return (
    <div>
      <h1>Leaderboard</h1>
      <p className="muted">
        Everyone starts with $100,000. Ranked by total return at live prices. Updates every minute; only
        wallets with at least one trade are listed.
      </p>
      <div className="card table-card">
        {leaders === null ? (
          <div className="empty">
            <Spinner />
          </div>
        ) : leaders.length === 0 ? (
          <p className="empty muted">No traders yet. Be the first!</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Trader</th>
                <th className="num">Value</th>
                <th className="num">Return</th>
                <th className="num hide-sm">Trades</th>
              </tr>
            </thead>
            <tbody>
              {leaders.map((l) => (
                <tr key={l.username} className={l.username === user ? "me" : ""}>
                  <td className="rank">{l.rank <= 3 ? ["🥇", "🥈", "🥉"][l.rank - 1] : l.rank}</td>
                  <td>{l.username}</td>
                  <td className="num mono">{money(l.equity)}</td>
                  <td className="num">
                    <Change value={l.return_pct} />
                  </td>
                  <td className="num hide-sm">{l.trades}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
