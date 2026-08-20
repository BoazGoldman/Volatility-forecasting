/**
 * One forecast row, exactly as both `/forecasts` and the exported JSON file return it.
 * The band arrives already computed -- the browser no longer picks an anchor or derives
 * bounds from sigma, so what is drawn is what the model actually predicted.
 */
export type SavedForecast = {
  forecast_time: string;
  target_time: string;
  anchor_close: number;
  sigma: number;
  low: number;
  high: number;
  baseline: number;
};
