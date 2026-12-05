export type Kind = "stock" | "crypto";

export interface Quote {
  p: string;
  ref: string | null;
  chg: number | null;
  ts: number;
}

export interface Asset {
  symbol: string;
  name: string;
  kind: Kind;
  etf: boolean;
  open: boolean;
  quote: Quote | null;
}

export interface AssetsResponse {
  us_market_open: boolean;
  stocks_enabled: boolean;
  fee_rate: string;
  starting_cash: string;
  assets: Asset[];
}

export interface Position {
  symbol: string;
  qty: string;
  cost: string;
  value: string;
  price: string | null;
  avg_price: string;
  pnl: string;
  pnl_pct: number;
  reserved: string;
}

export interface OpenOrder {
  id: number;
  symbol: string;
  side: "buy" | "sell";
  qty: string;
  limit_price: string;
  reserved: string;
  created_at: string;
}

export interface Portfolio {
  username: string;
  cash: string;
  available_cash: string;
  reserved_cash: string;
  invested: string;
  equity: string;
  starting_cash: string;
  return_pct: number;
  positions: Position[];
  open_orders: OpenOrder[];
}

export interface Trade {
  id: number;
  symbol: string;
  side: "buy" | "sell";
  qty: string;
  price: string;
  fee: string;
  total: string;
  ts: string;
  type: "market" | "limit";
  note?: string | null;
}

export interface ClosedOrder {
  id: number;
  symbol: string;
  side: "buy" | "sell";
  qty: string;
  limit_price: string;
  status: "filled" | "cancelled";
  created_at: string;
  closed_at: string | null;
}

export interface BotMeta {
  key: string;
  name: string;
  emoji: string;
  color: string;
  style: string;
  tagline: string;
}

export interface BotSummary extends BotMeta {
  equity: string;
  return_pct: number;
  cash_pct: number;
  holdings: { symbol: string; pct: number }[];
  trades: number;
  status: string;
  last_run: string | null;
}

export interface BotDetail extends BotMeta {
  rules: string[];
  why: string;
  risks: string;
  source: string;
  universe: string[];
  every_s: number;
  status: string;
  last_run: string | null;
  portfolio: Omit<Portfolio, "username">;
  history: { ts: string; equity: string }[];
  trades: Trade[];
  orders: ClosedOrder[];
}

export interface Leader {
  rank: number;
  username: string;
  is_bot: boolean;
  bot: BotMeta | null;
  equity: string;
  return_pct: number;
  trades: number;
  since: string;
}

export interface FxRates {
  base: "USD";
  date: string;
  rates: Record<string, number>;
}

export type Candle = [number, number, number, number, number];

export interface OrderRequest {
  symbol: string;
  side: "buy" | "sell";
  type: "market" | "limit";
  qty?: string;
  amount?: string;
  limit_price?: string;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: {
      "X-Requested-With": "mock-market",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data: unknown = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = (data as { detail?: unknown }).detail;
    const msg =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? "Please check the numbers you entered"
          : `Request failed (${res.status})`;
    throw new ApiError(msg, res.status);
  }
  return data as T;
}

export const api = {
  assets: () => request<AssetsResponse>("GET", "/api/assets"),
  fx: () => request<FxRates>("GET", "/api/fx"),
  me: () => request<{ username: string | null }>("GET", "/api/me"),
  signup: (username: string, password: string) =>
    request<{ username: string }>("POST", "/api/auth/signup", { username, password }),
  login: (username: string, password: string) =>
    request<{ username: string }>("POST", "/api/auth/login", { username, password }),
  logout: () => request<{ ok: boolean }>("POST", "/api/auth/logout"),
  deleteAccount: () => request<{ ok: boolean }>("DELETE", "/api/account"),
  portfolio: () => request<Portfolio>("GET", "/api/portfolio"),
  trades: () => request<{ trades: Trade[]; orders: ClosedOrder[] }>("GET", "/api/trades"),
  history: () => request<{ points: { ts: string; equity: string }[] }>("GET", "/api/history"),
  candles: (symbol: string, interval: string) =>
    request<{ candles: Candle[]; source: string }>(
      "GET",
      `/api/candles/${encodeURIComponent(symbol)}?interval=${interval}`,
    ),
  order: (o: OrderRequest) =>
    request<{ status: "filled" | "open"; qty?: string; price?: string; total?: string; order_id?: number }>(
      "POST",
      "/api/orders",
      o,
    ),
  cancel: (id: number) => request<{ ok: boolean }>("DELETE", `/api/orders/${id}`),
  reset: () => request<{ ok: boolean }>("POST", "/api/reset"),
  bots: () => request<{ bots: BotSummary[]; stock_history: boolean }>("GET", "/api/bots"),
  bot: (key: string) => request<BotDetail>("GET", `/api/bots/${encodeURIComponent(key)}`),
  leaderboard: () => request<{ leaders: Leader[] }>("GET", "/api/leaderboard"),
};
