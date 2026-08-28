import { createPriceChart, type ChartPoint } from "./chartCore";
import type { SavedForecast } from "./forecastTypes";

export type HourlyPoint = ChartPoint;

const MS_PER_HOUR = 3_600_000;
const HORIZON_HOURS = 4;
const MS_HORIZON = HORIZON_HOURS * MS_PER_HOUR;

export function hourlyPointsFromApi(apiPoints: HourlyPoint[]): HourlyPoint[] {
  const sorted = [...apiPoints].sort((a, b) => a.time - b.time);
  if (sorted.length === 0) return sorted;
  // One synthetic future slot so the latest cone has room to project ahead.
  return [...sorted, { time: sorted[sorted.length - 1].time + MS_HORIZON, close: null }];
}

function sameLocalHour(a: number, b: number): boolean {
  const x = new Date(a);
  const y = new Date(b);
  return (
    x.getFullYear() === y.getFullYear() &&
    x.getMonth() === y.getMonth() &&
    x.getDate() === y.getDate() &&
    x.getHours() === y.getHours()
  );
}

const chart = createPriceChart({
  elementId: "chart-1h",
  visibleCount: 12,
  futureSlotMs: MS_HORIZON,
  xPadFraction: 0.01,
  isCurrentPeriod: (ms) => sameLocalHour(ms, Date.now()),
  showAnchor: true,
  currentLabel: "Current hour price: ",
});

export function drawOneHourChart(points: HourlyPoint[], forecasts: SavedForecast[]) {
  chart.draw(points, forecasts);
}
