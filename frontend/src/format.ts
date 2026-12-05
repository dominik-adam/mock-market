/**
 * Display currency. Wallets and the API are always in USD; every amount shown goes through
 * `money`/`price`, which convert at `rate` (units of `code` per 1 USD).
 */
const display = { code: "USD", rate: 1 };
const moneyFmt = new Map<string, Intl.NumberFormat>();

export function setDisplayCurrency(code: string, rate: number): void {
  display.code = code;
  display.rate = Number.isFinite(rate) && rate > 0 ? rate : 1;
}

export function displayCurrency(): { code: string; rate: number } {
  return { ...display };
}

/** USD -> display currency. */
export function fromUsd(n: number): number {
  return n * display.rate;
}

/** Display currency -> USD (for amounts the user types). */
export function toUsd(n: number): number {
  return n / display.rate;
}

function num(v: string | number): number {
  return typeof v === "string" ? Number(v) : v;
}

/** A USD amount in the display currency with its usual decimals: $1,234.56, €1,143.04, CZK 27,888.30. */
export function money(v: string | number): string {
  const n = num(v);
  if (!Number.isFinite(n)) return "—";
  let f = moneyFmt.get(display.code);
  if (!f) {
    f = new Intl.NumberFormat("en-US", { style: "currency", currency: display.code });
    moneyFmt.set(display.code, f);
  }
  return f.format(fromUsd(n));
}

/** A USD price in the display currency, with as many decimals as it needs: $64,123.45, $0.00001234. */
export function price(v: string | number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const n0 = num(v);
  if (!Number.isFinite(n0)) return "—";
  const n = fromUsd(n0);
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: display.code,
    ...priceDigits(n),
  }).format(n);
}

/** Fraction digits for a price of size n. */
export function priceDigits(n: number): { minimumFractionDigits: number; maximumFractionDigits: number } {
  const abs = Math.abs(n);
  let digits = 2;
  if (abs > 0 && abs < 1) digits = Math.min(10, Math.max(4, 3 - Math.floor(Math.log10(abs))));
  else if (abs < 10) digits = 4;
  return { minimumFractionDigits: abs >= 10 ? 2 : Math.min(digits, 4), maximumFractionDigits: digits };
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
