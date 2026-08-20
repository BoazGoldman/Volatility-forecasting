import { createPriceChart, type ChartPoint } from "./chartCore";
import type { SavedForecast } from "./forecastTypes";

export type DailyPoint = ChartPoint & { label?: string };

const MS_PER_DAY = 86_400_000;

export function dailyPointsFromApi(apiPoints: DailyPoint[]): DailyPoint[] {
  if (apiPoints.length === 0) return [];
  const sorted = [...apiPoints].sort((a, b) => a.time - b.time);
  const tomorrow = sorted[sorted.length - 1].time + MS_PER_DAY;
  const d = new Date(tomorrow);
  // One synthetic future slot so the latest cone has room to project ahead.
  return [...sorted, { time: tomorrow, close: null, label: `${d.getUTCMonth() + 1}/${d.getUTCDate()}` }];
}

function sameLocalDay(a: number, b: number): boolean {
  const x = new Date(a);
  const y = new Date(b);
  return x.getFullYear() === y.getFullYear() && x.getMonth() === y.getMonth() && x.getDate() === y.getDate();
}

const chart = createPriceChart({
  elementId: "chart-7d",
  visibleCount: 8,
  futureSlotMs: MS_PER_DAY,
  xPadFraction: 0.02,
  tickAmount: 9,
  isCurrentPeriod: (ms) => sameLocalDay(ms, Date.now()),
  showAnchor: false,
  currentLabel: "Current day price: ",
});

export function drawSevenDayChart(points: DailyPoint[], forecasts: SavedForecast[]) {
  chart.draw(points, forecasts);
}
