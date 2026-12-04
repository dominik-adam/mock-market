import { useEffect, useRef, useState } from "react";
import type { Kind } from "../api";
import { direction, pct } from "../format";

function hue(symbol: string): number {
  let h = 0;
  for (const ch of symbol) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

export function AssetIcon({ symbol, kind }: { symbol: string; kind: Kind }) {
  const h = hue(symbol);
  return (
    <span
      className={`asset-icon ${kind}`}
      style={{ background: `linear-gradient(135deg, hsl(${h} 75% 52%), hsl(${(h + 40) % 360} 80% 42%))` }}
      aria-hidden
    >
      {symbol.slice(0, symbol.length > 4 ? 3 : 4)}
    </span>
  );
}

export function Change({ value }: { value: number | null | undefined }) {
  return <span className={`chg ${direction(value)}`}>{pct(value)}</span>;
}

/** Re-renders with a brief green/red flash whenever the value moves. */
export function Flash({ value, children }: { value: number; children: React.ReactNode }) {
  const prev = useRef(value);
  const [flash, setFlash] = useState<"" | "up" | "down">("");
  useEffect(() => {
    if (value === prev.current) return;
    const dir = value > prev.current ? "up" : "down";
    prev.current = value;
    setFlash(dir);
    const t = setTimeout(() => setFlash(""), 700);
    return () => clearTimeout(t);
  }, [value]);
  return <span className={`flash ${flash}`}>{children}</span>;
}

export function Spinner() {
  return <span className="spinner" aria-label="Loading" />;
}
