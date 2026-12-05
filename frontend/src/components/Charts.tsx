import {
  AreaSeries,
  CandlestickSeries,
  ColorType,
  createChart,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { api, type Candle } from "../api";
import { useApp, useQuote } from "../store";

const UP = "#16a34a";
const DOWN = "#e11d48";

function baseOptions() {
  const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const text = dark ? "#a8b0c8" : "#4b5570";
  const grid = dark ? "rgba(255,255,255,0.05)" : "rgba(15,23,42,0.06)";
  return {
    autoSize: true,
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: text,
      fontFamily: "inherit",
      attributionLogo: true,
    },
    grid: { vertLines: { color: grid }, horzLines: { color: grid } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false },
    crosshair: { mode: 0 },
  } as const;
}

const SECONDS: Record<string, number> = { "1m": 60, "15m": 900, "1h": 3600, "1d": 86400 };
export const INTERVALS = Object.keys(SECONDS);

function precisionFor(p: number) {
  if (p >= 10) return { precision: 2, minMove: 0.01 };
  if (p >= 1) return { precision: 4, minMove: 0.0001 };
  const d = Math.min(10, Math.max(4, 3 - Math.floor(Math.log10(p))));
  return { precision: d, minMove: Number(`1e-${d}`) };
}

export function PriceChart({ symbol, interval }: { symbol: string; interval: string }) {
  const el = useRef<HTMLDivElement>(null);
  const series = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const last = useRef<Candle | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "empty" | "error">("loading");
  const [source, setSource] = useState("");
  const quote = useQuote(symbol);
  const { rate } = useApp(); // candles come in USD; show them in the display currency

  useEffect(() => {
    if (!el.current) return;
    const chart: IChartApi = createChart(el.current, baseOptions());
    const s = chart.addSeries(CandlestickSeries, {
      upColor: UP,
      downColor: DOWN,
      wickUpColor: UP,
      wickDownColor: DOWN,
      borderVisible: false,
    });
    series.current = s;
    last.current = null;
    let alive = true;
    setState("loading");
    api
      .candles(symbol, interval)
      .then(({ candles: raw, source }) => {
        let candles = raw;
        if (!alive) return;
        setSource(source);
        if (candles.length === 0) return setState("empty");
        candles = candles.map(([t, o, h, l, c]) => [t, o * rate, h * rate, l * rate, c * rate]);
        const ref = candles[candles.length - 1]![4];
        s.applyOptions({ priceFormat: { type: "price", ...precisionFor(ref) } });
        s.setData(
          candles.map(([t, o, h, l, c]) => ({ time: t as UTCTimestamp, open: o, high: h, low: l, close: c })),
        );
        last.current = candles[candles.length - 1]!;
        chart.timeScale().fitContent();
        setState("ok");
      })
      .catch(() => alive && setState("error"));
    return () => {
      alive = false;
      series.current = null;
      chart.remove();
    };
  }, [symbol, interval, rate]);

  // Live: extend the last candle (or start a new one) with each streamed price.
  useEffect(() => {
    const s = series.current;
    const prev = last.current;
    if (!s || !prev || !quote) return;
    const p = Number(quote.p) * rate;
    const step = SECONDS[interval] ?? 60;
    const bucket = Math.floor(quote.ts / step) * step;
    if (bucket < prev[0]) return;
    const next: Candle =
      bucket === prev[0]
        ? [prev[0], prev[1], Math.max(prev[2], p), Math.min(prev[3], p), p]
        : [bucket, prev[4], Math.max(prev[4], p), Math.min(prev[4], p), p];
    last.current = next;
    s.update({
      time: next[0] as UTCTimestamp,
      open: next[1],
      high: next[2],
      low: next[3],
      close: next[4],
    });
  }, [quote, interval, rate]);

  return (
    <div className="chart-wrap">
      <div ref={el} className="chart" />
      {state !== "ok" && (
        <div className="chart-msg">
          {state === "loading" && "Loading chart…"}
          {state === "error" && "Chart data is unavailable right now."}
          {state === "empty" &&
            (source === "recorded"
              ? "No recorded trades yet for this range. Stock candles are built from live trades since launch, so they fill in while the US market is open."
              : "No data yet.")}
        </div>
      )}
    </div>
  );
}

export function EquityChart({ points, start }: { points: { ts: string; equity: string }[]; start: number }) {
  const { rate } = useApp();
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current || points.length === 0) return;
    const chart = createChart(el.current, {
      ...baseOptions(),
      handleScroll: false,
      handleScale: false,
    });
    const lastEq = Number(points[points.length - 1]!.equity);
    const up = lastEq >= start;
    const startShown = start * rate;
    const color = up ? UP : DOWN;
    const s = chart.addSeries(AreaSeries, {
      lineColor: color,
      topColor: up ? "rgba(22,163,74,0.35)" : "rgba(225,29,72,0.35)",
      bottomColor: "rgba(0,0,0,0)",
      lineWidth: 2,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    // One point per second at most (the chart requires strictly increasing times).
    const seen = new Map<number, number>();
    for (const p of points) seen.set(Math.floor(Date.parse(p.ts) / 1000), Number(p.equity) * rate);
    s.setData([...seen.entries()].map(([t, v]) => ({ time: t as UTCTimestamp, value: v })));
    s.createPriceLine({
      price: startShown,
      color: "rgba(127,127,127,0.6)",
      lineStyle: 2,
      lineWidth: 1,
      title: "start",
    });
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [points, start, rate]);
  return (
    <div className="chart-wrap small">
      <div ref={el} className="chart" />
    </div>
  );
}
