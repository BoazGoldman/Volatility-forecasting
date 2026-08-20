import type { SavedForecast } from "./graphs/forecastTypes";
import {
  dailyPointsFromApi,
  drawSevenDayChart,
  type DailyPoint,
} from "./graphs/sevenDayChart";
import {
  drawOneHourChart,
  hourlyPointsFromApi,
  type HourlyPoint,
} from "./graphs/oneHourChart";

const BINANCE_SYMBOL = "BTCUSDT";
const BINANCE_PAIR = "BTC/USDT";
const API_BASE =
  (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_API_BASE ??
  "http://127.0.0.1:8000";

const MS_PER_HOUR = 3_600_000;

const SERIES_FAST = "10m_4h";
const SERIES_DAILY = "1h_24h_at_00utc";

const MARKET_DAILY_URL = `${API_BASE}/market/daily?symbol=${encodeURIComponent(BINANCE_SYMBOL)}&days=7`;
const MARKET_HOURLY_URL = `${API_BASE}/market/hourly?symbol=${encodeURIComponent(BINANCE_SYMBOL)}&hours=12`;

const chartTitleEl = document.getElementById("chart-title");
const rest7dStatusEl = document.getElementById("rest-7d-status");
const rest1hStatusEl = document.getElementById("rest-1h-status");
const vol1hSigmaEl = document.getElementById("vol-1h-sigma");
const inBound1hEl = document.getElementById("in-bound-1h");
const lastUpdated1hEl = document.getElementById("last-updated-1h");
const until1hEl = document.getElementById("until-1h");
const forecastSuccessRate1hEl = document.getElementById("forecast-success-rate-1h");
const vol24hSigmaEl = document.getElementById("vol-24h-sigma");
const ydayBandEl = document.getElementById("yday-band");
const lastUpdated7dEl = document.getElementById("last-updated-7d");
const until7dEl = document.getElementById("until-7d");
const forecastSuccessRateEl = document.getElementById("forecast-success-rate");
const graphSelectEl = document.getElementById("graph-select") as HTMLSelectElement | null;
const graph7dEl = document.getElementById("graph-7d");
const graph1hEl = document.getElementById("graph-1h");

let fastPoints: HourlyPoint[] = [];
let dailyPoints: DailyPoint[] = [];
let fastRows: SavedForecast[] = [];
let dailyRows: SavedForecast[] = [];
let fastLoaded = false;
let dailyLoaded = false;
let activeGraph: "1h" | "7d" = "1h";

// ---------------------------------------------------------------- small utilities

function formatLocal(ms: number): string {
  if (!Number.isFinite(ms)) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZoneName: "short",
  }).format(new Date(ms));
}

function paint(el: HTMLElement | null, text: string, tone: "buy" | "sell" | "neutral") {
  if (!el) return;
  el.textContent = text;
  el.classList.remove("buy", "sell", "neutral");
  el.classList.add(tone);
}

/** Overlapping calls share one in-flight promise instead of stacking fetches. */
function singleFlight(fn: () => Promise<void>): () => Promise<void> {
  let inFlight: Promise<void> | null = null;
  return () => {
    if (inFlight) return inFlight;
    inFlight = fn().finally(() => {
      inFlight = null;
    });
    return inFlight;
  };
}

/**
 * Re-run `job` at `offsetMs` past every wall-clock multiple of `intervalMs`, pausing
 * while the tab is hidden and catching up on return. The epoch begins on a UTC midnight,
 * so multiples of 10 minutes land on :00/:10 and multiples of 12 hours on 00:00/12:00.
 *
 * The offset matters: the loop stamps a forecast on the boundary but only finishes
 * writing it a few seconds later. Polling exactly on the boundary therefore always
 * fetches the previous one and shows it for the whole cycle.
 */
function scheduleAligned(intervalMs: number, job: () => void, offsetMs = 0): void {
  let timer: ReturnType<typeof setTimeout> | null = null;

  const disarm = () => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
  };
  const arm = () => {
    disarm();
    if (document.visibilityState !== "visible") return;
    timer = setTimeout(
      () => {
        timer = null;
        job();
        arm();
      },
      Math.max(1_000, (() => {
        const since = Date.now() % intervalMs;
        return since < offsetMs ? offsetMs - since : intervalMs - since + offsetMs;
      })()),
    );
  };

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "visible") {
      disarm();
      return;
    }
    job();
    arm();
  });
  arm();
}

/**
 * Candles keyed by when they closed, not when they opened -- a candle's close price
 * belongs at the instant it was set. Still-forming candles are dropped, so the line ends
 * on the same settled price the forecast anchored to.
 */
async function fetchCandles(url: string): Promise<{ time: number; close: number }[]> {
  const res = await fetch(url, { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const payload = (await res.json()) as {
    candles?: Array<{ close_time: string; close: number }>;
  };
  const now = Date.now();
  return (payload.candles ?? [])
    .map((c) => ({ time: Date.parse(c.close_time), close: Number(c.close) }))
    .filter((p) => Number.isFinite(p.time) && Number.isFinite(p.close) && p.time <= now)
    .sort((a, b) => a.time - b.time);
}

/**
 * The API response and the exported JSON file are identical in shape, so this is one
 * parser over two URLs. The file is a straight fallback when the API is unreachable.
 */
async function loadForecasts(series: string, fallbackFile: string): Promise<SavedForecast[]> {
  const sources = [`${API_BASE}/forecasts?series=${encodeURIComponent(series)}`, fallbackFile];
  for (const url of sources) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) continue;
      const payload = (await res.json()) as { forecasts?: SavedForecast[] };
      if (!Array.isArray(payload.forecasts)) continue;
      const rows = payload.forecasts
        .filter(
          (r) =>
            r &&
            Number.isFinite(Date.parse(r.forecast_time)) &&
            Number.isFinite(Date.parse(r.target_time)) &&
            Number.isFinite(Number(r.low)) &&
            Number.isFinite(Number(r.high)),
        )
        .sort((a, b) => Date.parse(a.forecast_time) - Date.parse(b.forecast_time));
      if (rows.length > 0) return rows;
    } catch {
      // fall through to the next source
    }
  }
  return [];
}

// ------------------------------------------------------------------ scoring bands

type Points = { time: number; close: number | null }[];
type Verdict = { inside: boolean; outsideFrac: number; side: "inside" | "above" | "below" };

/** Last settled close at or before `ms`. Points are already keyed by close time. */
function settledCloseAt(points: Points, ms: number): number | null {
  let best: number | null = null;
  for (const p of points) {
    if (typeof p.close !== "number" || !Number.isFinite(p.close)) continue;
    if (p.time <= ms) best = p.close;
  }
  return best;
}

/** Score one forecast against what the price did, or null if it has not resolved yet. */
function verdictFor(row: SavedForecast, points: Points): Verdict | null {
  const target = Date.parse(row.target_time);
  if (!Number.isFinite(target) || target > Date.now()) return null;
  const actual = settledCloseAt(points, target);
  if (actual === null) return null;

  const low = Math.min(row.low, row.high);
  const high = Math.max(row.low, row.high);
  if (actual >= low && actual <= high) return { inside: true, outsideFrac: 0, side: "inside" };

  const anchor = row.anchor_close || 1;
  return actual > high
    ? { inside: false, outsideFrac: (actual - high) / anchor, side: "above" }
    : { inside: false, outsideFrac: (low - actual) / anchor, side: "below" };
}

/** Coverage across every forecast whose target has passed. */
function renderCoverage(el: HTMLElement | null, rows: SavedForecast[], points: Points) {
  let total = 0;
  let inside = 0;
  for (const row of rows) {
    const v = verdictFor(row, points);
    if (!v) continue;
    total += 1;
    if (v.inside) inside += 1;
  }
  if (total === 0) {
    paint(el, "no resolved forecasts yet", "neutral");
    return;
  }
  const rate = (inside / total) * 100;
  // A one-sigma band should hold about 68% of the time. Well above that is not a better
  // model, it is an overstated sigma, so both directions are flagged the same way.
  const calibrated = rate >= 55 && rate <= 80;
  paint(el, `${rate.toFixed(1)}% (${inside}/${total}) · target ~68%`, calibrated ? "buy" : "sell");
}

function renderLatest(
  rows: SavedForecast[],
  points: Points,
  els: { sigma: HTMLElement | null; result: HTMLElement | null; updated: HTMLElement | null; until: HTMLElement | null },
) {
  const latest = rows.length > 0 ? rows[rows.length - 1] : null;
  if (!latest) {
    if (els.sigma) els.sigma.textContent = "—";
    if (els.updated) els.updated.textContent = "—";
    if (els.until) els.until.textContent = "—";
    paint(els.result, "—", "neutral");
    return;
  }

  if (els.sigma) els.sigma.textContent = `${(latest.sigma * 100).toFixed(3)}%`;
  if (els.updated) els.updated.textContent = formatLocal(Date.parse(latest.forecast_time));
  // Taken from the forecast itself rather than the clock, so a stale forecast shows a
  // validity window that has already expired instead of a fresh-looking one.
  if (els.until) els.until.textContent = formatLocal(Date.parse(latest.target_time));

  const resolved = [...rows].reverse().find((r) => verdictFor(r, points) !== null);
  const v = resolved ? verdictFor(resolved, points) : null;
  if (!v) {
    paint(els.result, "pending", "neutral");
    return;
  }
  paint(
    els.result,
    v.inside ? "Inside band" : `${(v.outsideFrac * 100).toFixed(3)}% ${v.side}`,
    v.inside ? "buy" : "sell",
  );
}

// ------------------------------------------------------------------------- panes

function renderFast() {
  drawOneHourChart(fastPoints, fastRows);
  renderLatest(fastRows, fastPoints, {
    sigma: vol1hSigmaEl,
    result: inBound1hEl,
    updated: lastUpdated1hEl,
    until: until1hEl,
  });
  renderCoverage(forecastSuccessRate1hEl, fastRows, fastPoints);
}

function renderDaily() {
  drawSevenDayChart(dailyPoints, dailyRows);
  renderLatest(dailyRows, dailyPoints, {
    sigma: vol24hSigmaEl,
    result: ydayBandEl,
    updated: lastUpdated7dEl,
    until: until7dEl,
  });
  renderCoverage(forecastSuccessRateEl, dailyRows, dailyPoints);
}

const loadFast = singleFlight(async () => {
  if (document.visibilityState !== "visible") return;
  paint(rest1hStatusEl, "Loading…", "neutral");
  try {
    fastPoints = hourlyPointsFromApi(await fetchCandles(MARKET_HOURLY_URL));
    fastRows = await loadForecasts(SERIES_FAST, "/forecasts_4h.json");
    fastLoaded = true;
    renderFast();
    paint(rest1hStatusEl, "", "neutral");
  } catch (e) {
    fastLoaded = false;
    fastPoints = [];
    renderFast();
    paint(rest1hStatusEl, "Failed — hourly data unavailable", "sell");
    console.error("4h pane", e);
  }
});

const loadDaily = singleFlight(async () => {
  if (document.visibilityState !== "visible") return;
  paint(rest7dStatusEl, "Loading…", "neutral");
  try {
    dailyPoints = dailyPointsFromApi(await fetchCandles(MARKET_DAILY_URL));
    dailyRows = await loadForecasts(SERIES_DAILY, "/forecasts_24h.json");
    dailyLoaded = true;
    renderDaily();
    paint(rest7dStatusEl, "", "neutral");
  } catch (e) {
    dailyLoaded = false;
    dailyPoints = [];
    renderDaily();
    paint(rest7dStatusEl, "Failed — daily data unavailable", "sell");
    console.error("7d pane", e);
  }
});

function setActiveGraph(next: "1h" | "7d") {
  activeGraph = next;
  const showFast = next === "1h";
  if (graph1hEl) graph1hEl.classList.toggle("is-hidden", !showFast);
  if (graph7dEl) graph7dEl.classList.toggle("is-hidden", showFast);
  if (chartTitleEl) {
    chartTitleEl.textContent = `${BINANCE_PAIR} (${showFast ? "4h" : "24h"} forecast)`;
  }

  requestAnimationFrame(() => {
    if (showFast) {
      if (fastLoaded) renderFast();
      else void loadFast();
    } else {
      if (dailyLoaded) renderDaily();
      else void loadDaily();
    }
  });
}

// -------------------------------------------------------------------- wiring

// Measured write lag after a boundary is ~4s; 20s leaves room for a slow fetch or fit
// without adding meaningful staleness.
const WRITE_LAG_MS = 20_000;

// The fast series produces a forecast every 10 minutes; for the daily one, twice-daily
// reloads are plenty for a chart of settled daily closes.
scheduleAligned(10 * 60 * 1000, () => void loadFast(), WRITE_LAG_MS);
scheduleAligned(12 * MS_PER_HOUR, () => void loadDaily(), WRITE_LAG_MS);

let resizeTimer: ReturnType<typeof setTimeout> | undefined;
window.addEventListener("resize", () => {
  if (resizeTimer) clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => (activeGraph === "1h" ? renderFast() : renderDaily()), 120);
});

if (graphSelectEl) {
  graphSelectEl.addEventListener("change", () =>
    setActiveGraph(graphSelectEl.value === "7d" ? "7d" : "1h"),
  );
}
setActiveGraph(graphSelectEl?.value === "7d" ? "7d" : "1h");

// Warm the inactive pane at startup so switching tabs is instant.
void loadFast();
void loadDaily();
