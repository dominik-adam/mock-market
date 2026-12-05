import { useEffect, useState } from "react";
import { api, type Leader } from "../api";
import { Change, Spinner } from "../components/Bits";
import { BotAvatar, BotTag } from "../components/BotAvatar";
import { money } from "../format";
import { navigate, useApp } from "../store";

type Who = "all" | "humans" | "bots";

export function Leaderboard() {
  const { user } = useApp();
  const [leaders, setLeaders] = useState<Leader[] | null>(null);
  const [who, setWho] = useState<Who>("all");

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

  const shown = (leaders ?? []).filter((l) => (who === "all" ? true : who === "bots" ? l.is_bot : !l.is_bot));

  return (
    <div>
      <h1>Leaderboard</h1>
      <p className="muted">
        Everyone starts with $100,000. Ranked by total return at live prices. Updates every minute; only
        wallets with at least one trade are listed (bots always are). Can you beat the{" "}
        <a
          href="/bots"
          onClick={(e) => {
            e.preventDefault();
            navigate("/bots");
          }}
        >
          bots
        </a>
        ? Click a bot to see how it trades.
      </p>
      <div className="seg small-seg">
        {(["all", "humans", "bots"] as const).map((w) => (
          <button key={w} aria-pressed={who === w} onClick={() => setWho(w)}>
            {w === "all" ? "Everyone" : w === "humans" ? "Humans" : "Bots"}
          </button>
        ))}
      </div>
      <div className="card table-card">
        {leaders === null ? (
          <div className="empty">
            <Spinner />
          </div>
        ) : shown.length === 0 ? (
          <p className="empty muted">{who === "bots" ? "No bots yet." : "No traders yet. Be the first!"}</p>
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
              {shown.map((l) => (
                <tr
                  key={l.username}
                  className={`${l.username === user ? "me" : ""} ${l.bot ? "clickable" : ""}`}
                  onClick={l.bot ? () => navigate(`/bots/${l.bot?.key}`) : undefined}
                >
                  <td className="rank">{l.rank <= 3 ? ["🥇", "🥈", "🥉"][l.rank - 1] : l.rank}</td>
                  <td>
                    {l.bot ? (
                      <span className="trader">
                        <BotAvatar bot={l.bot} size={28} />
                        <span>
                          {l.username} <BotTag />
                          <br />
                          <small className="muted">{l.bot.style}</small>
                        </span>
                      </span>
                    ) : (
                      <span className="trader">
                        <span className="human-avatar" aria-hidden>
                          {l.username.slice(0, 1).toUpperCase()}
                        </span>
                        {l.username}
                      </span>
                    )}
                  </td>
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
