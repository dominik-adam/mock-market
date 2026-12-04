const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

/** Dollars with cents: $1,234.56 */
export function money(v: string | number): string {
  const n = typeof v === "string" ? Number(v) : v;
  return Number.isFinite(n) ? usd2.format(n) : "—";
}

/** A price with as many decimals as it needs: $64,123.45, $1.2345, $0.00001234. */
export function price(v: string | number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const n = typeof v === "string" ? Number(v) : v;
  if (!Number.isFinite(n)) return "—";
  const abs = Math.abs(n);
  let digits = 2;
  if (abs > 0 && abs < 1) digits = Math.min(10, Math.max(4, 3 - Math.floor(Math.log10(abs))));
  else if (abs < 10) digits = 4;
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: abs >= 10 ? 2 : Math.min(digits, 4),
    maximumFractionDigits: digits,
  }).format(n);
}

export function pct(v: number | null | undefined, signed = true): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  const s = `${Math.abs(v).toFixed(2)}%`;
  if (!signed) return s;
  return v > 0 ? `+${s}` : v < 0 ? `−${s}` : s;
}

/** Quantity without float noise or trailing zeros, max 8 decimals. */
export function qty(v: string | number): string {
  const n = typeof v === "string" ? Number(v) : v;
  if (!Number.isFinite(n)) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 }).format(n);
}

export function direction(v: number | null | undefined): "up" | "down" | "flat" {
  if (v === null || v === undefined || !Number.isFinite(v) || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}

export function when(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

/** Parse a user-typed number like "1,000.50" or "1000,5"; null if not a positive number. */
export function parseAmount(raw: string): number | null {
  const s = raw.trim().replace(/\s/g, "");
  if (!s) return null;
  const normalized = /^\d+,\d{1,2}$/.test(s) ? s.replace(",", ".") : s.replace(/,/g, "");
  if (!/^\d*\.?\d+$/.test(normalized) && !/^\d+\.$/.test(normalized)) return null;
  const n = Number(normalized);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** A number as a plain decimal string for the API (no exponent), max 8 decimals. */
export function toDecimal(n: number): string {
  return n.toFixed(8).replace(/\.?0+$/, "");
}
