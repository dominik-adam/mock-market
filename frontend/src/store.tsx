import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { api, type AssetsResponse, type Quote } from "./api";

/* ---------- live prices (one EventSource for the whole app) ---------- */

export interface FillEvent {
  order_id: number;
  symbol: string;
  side: "buy" | "sell";
  qty: string;
  price: string;
}

type Listener = () => void;

class PriceStore {
  quotes: Record<string, Quote> = {};
  connected = false;
  private listeners = new Set<Listener>();
  private fillListeners = new Set<(f: FillEvent) => void>();
  private es: EventSource | null = null;

  subscribe = (l: Listener) => {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  };

  onFill(l: (f: FillEvent) => void) {
    this.fillListeners.add(l);
    return () => {
      this.fillListeners.delete(l);
    };
  }

  private emit() {
    this.listeners.forEach((l) => l());
  }

  merge(update: Record<string, Quote>) {
    this.quotes = { ...this.quotes, ...update };
    this.emit();
  }

  /** (Re)connect, e.g. after login so the stream carries this user's fill notifications. */
  connect() {
    this.es?.close();
    const es = new EventSource("/api/stream");
    this.es = es;
    es.addEventListener("prices", (e) => this.merge(JSON.parse((e as MessageEvent<string>).data)));
    es.addEventListener("fill", (e) => {
      const f = JSON.parse((e as MessageEvent<string>).data) as FillEvent;
      this.fillListeners.forEach((l) => l(f));
    });
    es.onopen = () => {
      this.connected = true;
      this.emit();
    };
    es.onerror = () => {
      this.connected = false;
      this.emit();
    };
  }
}

export const prices = new PriceStore();

export function useQuotes(): Record<string, Quote> {
  return useSyncExternalStore(prices.subscribe, () => prices.quotes);
}

export function useQuote(symbol: string): Quote | undefined {
  return useSyncExternalStore(prices.subscribe, () => prices.quotes[symbol]);
}

export function useConnected(): boolean {
  return useSyncExternalStore(prices.subscribe, () => prices.connected);
}

/* ---------- app context: catalogue, session, toasts ---------- */

export interface Toast {
  id: number;
  text: string;
  tone: "ok" | "err" | "info";
}

interface AppCtx {
  catalog: AssetsResponse | null;
  user: string | null | undefined; // undefined = still loading
  setUser: (u: string | null) => void;
  toasts: Toast[];
  toast: (text: string, tone?: Toast["tone"]) => void;
  /** Bumped whenever the wallet changes (trade, fill, reset) so pages refetch. */
  walletVersion: number;
  walletChanged: () => void;
}

const Ctx = createContext<AppCtx | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [catalog, setCatalog] = useState<AssetsResponse | null>(null);
  const [user, setUserState] = useState<string | null | undefined>(undefined);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [walletVersion, setWalletVersion] = useState(0);

  const toast = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);

  const walletChanged = useCallback(() => setWalletVersion((v) => v + 1), []);

  const setUser = useCallback((u: string | null) => {
    setUserState(u);
    prices.connect();
  }, []);

  useEffect(() => {
    api
      .assets()
      .then((c) => {
        setCatalog(c);
        const seed: Record<string, Quote> = {};
        c.assets.forEach((a) => a.quote && (seed[a.symbol] = a.quote));
        prices.merge(seed);
      })
      .catch(() => toast("Couldn't load the market list", "err"));
    api
      .me()
      .then((m) => setUserState(m.username))
      .catch(() => setUserState(null));
    prices.connect();
  }, [toast]);

  useEffect(
    () =>
      prices.onFill((f) => {
        toast(
          `Limit order filled: ${f.side === "buy" ? "bought" : "sold"} ${Number(f.qty)} ${f.symbol} @ $${Number(f.price)}`,
          "ok",
        );
        walletChanged();
      }),
    [toast, walletChanged],
  );

  const value = useMemo(
    () => ({ catalog, user, setUser, toasts, toast, walletVersion, walletChanged }),
    [catalog, user, setUser, toasts, toast, walletVersion, walletChanged],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useApp outside AppProvider");
  return c;
}

/* ---------- tiny router (history API) ---------- */

const routeListeners = new Set<Listener>();
window.addEventListener("popstate", () => routeListeners.forEach((l) => l()));

export function navigate(to: string) {
  if (to === location.pathname + location.search) return;
  history.pushState(null, "", to);
  window.scrollTo(0, 0);
  routeListeners.forEach((l) => l());
}

export function usePath(): string {
  return useSyncExternalStore(
    (l) => {
      routeListeners.add(l);
      return () => routeListeners.delete(l);
    },
    () => location.pathname,
  );
}

export function Link({ to, children, className }: { to: string; children: ReactNode; className?: string }) {
  return (
    <a
      href={to}
      className={className}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
        e.preventDefault();
        navigate(to);
      }}
    >
      {children}
    </a>
  );
}
