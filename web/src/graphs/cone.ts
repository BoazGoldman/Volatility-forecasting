import type { SavedForecast } from "./forecastTypes";

/** Points drawn along each cone edge. Enough to read as a curve, few enough to stay cheap. */
const CONE_STEPS = 32;

export type ConePoint = { x: number; y: [number, number] };

/**
 * A forecast is not a rectangle. The uncertainty of the cumulative return grows with the
 * horizon -- it is zero at the moment of the forecast, because the price is known, and
 * reaches the full sigma only at the target. Drawing a constant-width box claims the
 * price could sit at the band edge one minute later, which the model never said.
 *
 * Intermediate widths use the square-root-of-time rule, sigma(k) = sigma_h * sqrt(k/h).
 * That is exact when per-step variance is flat across the horizon, and close whenever
 * persistence is high. The payload carries only the horizon total, not the variance path,
 * so this is the best reconstruction available client-side.
 */
export function buildCone(row: SavedForecast, sigmas: number): ConePoint[] {
  const x0 = Date.parse(row.forecast_time);
  const x1 = Date.parse(row.target_time);
  const anchor = Number(row.anchor_close);
  const sigma = Math.max(Number(row.sigma), 0);
  if (![x0, x1, anchor, sigma].every((v) => Number.isFinite(v)) || x1 <= x0 || anchor <= 0) {
    return [];
  }

  const points: ConePoint[] = [];
  for (let i = 0; i <= CONE_STEPS; i += 1) {
    const frac = i / CONE_STEPS;
    const spread = sigmas * sigma * Math.sqrt(frac);
    points.push({
      x: x0 + (x1 - x0) * frac,
      y: [anchor * (1 - spread), anchor * (1 + spread)],
    });
  }
  return points;
}

/**
 * Widest first, so the narrower cone layers on top of it.
 *
 * The coverage figures assume normal errors. The model is fitted with Student-t, whose
 * fatter tails put true coverage a little below both numbers -- which is exactly what the
 * empirical coverage tile measures, and the reason it is worth watching.
 */
export const CONE_LAYERS = [
  { sigmas: 2, label: "~95% (2σ)", color: "#FF6B6B", fillOpacity: 0.12 },
  { sigmas: 1, label: "~68% (1σ)", color: "#FFC857", fillOpacity: 0.2 },
] as const;

export type Cone = { label: string; color: string; fillOpacity: number; points: ConePoint[] };

/** Cones for the most recent forecast only; older ones would overlap into mush. */
export function conesForLatest(forecasts: SavedForecast[]): Cone[] {
  const latest = forecasts.length > 0 ? forecasts[forecasts.length - 1] : null;
  if (!latest) return [];
  return CONE_LAYERS.map((layer) => ({
    label: layer.label,
    color: layer.color,
    fillOpacity: layer.fillOpacity,
    points: buildCone(latest, layer.sigmas),
  })).filter((cone) => cone.points.length > 0);
}
