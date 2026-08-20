import ApexCharts from "apexcharts";
import type { ApexAxisChartSeries } from "apexcharts";
import type { SavedForecast } from "./forecastTypes";
import { conesForLatest, type Cone } from "./cone";

/** `time` is when the price was set -- a candle's close time, not its open. */
export type ChartPoint = { time: number; close: number | null };

/** The handful of things that actually differ between the fast and daily charts. */
export type ChartSpec = {
  elementId: string;
  /** Trailing points to plot. */
  visibleCount: number;
  /** Empty room kept past the last close, so the cone has somewhere to open into. */
  futureSlotMs: number;
  xPadFraction: number;
  tickAmount?: number;
  /** True when the hovered point is the period still in progress. */
  isCurrentPeriod: (ms: number) => boolean;
  currentLabel: string;
  /** The daily forecast always anchors to the close the line ends on, so a marker
   *  there is pure redundancy. The fast one anchors between candles, so it is not. */
  showAnchor: boolean;
};

const PRICE_LINE = "#5E97F6";
const MARKER_RING = "#FFFFFF";
const ANCHOR_DOT = "#FFC857";
const MARKER_COUNT = 12;
const CHART_HEIGHT = 360;
const PANEL_BG = "#0d1429";

function formatPrice(v: number): string {
  return v.toLocaleString(undefined, { maximumFractionDigits: 0 });
}

export function safeMinMax(nums: number[]): { min: number; max: number } | null {
  const xs = nums.filter((n) => Number.isFinite(n));
  if (xs.length === 0) return null;
  return { min: Math.min(...xs), max: Math.max(...xs) };
}

function localTimeZoneAbbrev(ms: number): string {
  try {
    const parts = new Intl.DateTimeFormat(undefined, { timeZoneName: "short" }).formatToParts(new Date(ms));
    const tz = parts.find((p) => p.type === "timeZoneName")?.value;
    return tz && tz.trim().length > 0 ? tz : "local";
  } catch {
    return "local";
  }
}

/** Tooltip heading. Shared, because two copies drifted: one printed real minutes and
 *  the other hardcoded ":00", which was invisible until a point landed off the hour. */
function formatStamp(ms: number): string {
  const d = new Date(ms);
  const month = d.toLocaleString(undefined, { month: "short" });
  const day = String(d.getDate()).padStart(2, "0");
  const hour = String(d.getHours()).padStart(2, "0");
  const minute = String(d.getMinutes()).padStart(2, "0");
  return `${month} ${day} ${hour}:${minute} (${localTimeZoneAbbrev(ms)})`;
}

function formatYLabel(v: unknown): string {
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n.toFixed(2) : "";
}

/** The close line is always the last series, after the cones it has to stay above. */
function closeSeriesIndexOf(w: any): number {
  const series = w?.config?.series;
  if (!Array.isArray(series)) return 0;
  const byName = series.findIndex((s: any) => String(s?.name ?? "").toLowerCase() === "close");
  return byName >= 0 ? byName : Math.max(0, series.length - 1);
}

export function createPriceChart(spec: ChartSpec) {
  let chart: ApexCharts | null = null;
  let host: HTMLElement | null = null;
  let ready = false;
  let pending: { points: ChartPoint[]; forecasts: SavedForecast[] } | null = null;

  function tooltip(): ApexCharts.ApexOptions["tooltip"] {
    return {
      theme: "dark",
      // Snap by x-position so hovering above or below a point still shows its close.
      shared: false,
      intersect: false,
      followCursor: false,
      custom: ({ seriesIndex, dataPointIndex, w }: any) => {
        const name = String(w?.config?.series?.[seriesIndex]?.name ?? "");
        const isAnchor = name === "Anchor";
        if (!isAnchor && seriesIndex !== closeSeriesIndexOf(w)) return "";
        if (dataPointIndex < 0) return "";
        const len = w?.config?.series?.[seriesIndex]?.data?.length ?? 0;
        if (isAnchor && dataPointIndex !== len - 1) return "";
        const pt = w?.config?.series?.[seriesIndex]?.data?.[dataPointIndex];
        const x = Number(pt?.x);
        const y = Number(pt?.y);
        if (!Number.isFinite(x) || !Number.isFinite(y)) return "";
        const label = isAnchor
          ? "Forecast anchored at: "
          : spec.isCurrentPeriod(x)
            ? spec.currentLabel
            : "Close: ";
        return `
          <div class="apexcharts-tooltip-title">${formatStamp(x)}</div>
          <div class="apexcharts-tooltip-series-group apexcharts-active" style="display:flex;">
            <span class="apexcharts-tooltip-marker" style="background-color:${isAnchor ? ANCHOR_DOT : PRICE_LINE};"></span>
            <div class="apexcharts-tooltip-text">
              <div class="apexcharts-tooltip-y-group">
                <span class="apexcharts-tooltip-text-y-label">${label}</span>
                <span class="apexcharts-tooltip-text-y-value">${y.toLocaleString(undefined, { maximumFractionDigits: 2 })}</span>
              </div>
            </div>
          </div>
        `;
      },
    };
  }

  function ensure(): ApexCharts | null {
    if (chart && host && document.body.contains(host)) return chart;
    ready = false;
    chart?.destroy();
    chart = null;

    const el = document.getElementById(spec.elementId);
    if (!el) return null;
    host = el;

    chart = new ApexCharts(el, {
      chart: {
        type: "line",
        // A number, not "100%": a hidden pane resolves to zero height and Apex then
        // falls back to its own default, which the container silently crops.
        height: CHART_HEIGHT,
        animations: { enabled: false },
        background: "#0d1429",
        toolbar: { show: false },
        zoom: { enabled: false },
        foreColor: "#9eabc9",
      },
      grid: { borderColor: "#253055", padding: { left: 8, right: 8, top: 6, bottom: 6 } },
      legend: { show: false },
      dataLabels: { enabled: false },
      markers: { size: 4, strokeColors: MARKER_RING, strokeWidth: 2, hover: { size: 6 }, discrete: [] },
      xaxis: {
        type: "datetime",
        labels: { datetimeUTC: false },
        axisBorder: { show: false },
        axisTicks: { show: false },
      },
      yaxis: [{ decimalsInFloat: 2, tickAmount: spec.tickAmount, labels: { formatter: formatYLabel } }],
      tooltip: tooltip(),
      stroke: { curve: "straight", width: 2 },
      fill: { type: "solid", opacity: 1 },
      series: [],
    });

    void chart.render().then(() => {
      ready = true;
      const queued = pending;
      if (queued) {
        pending = null;
        requestAnimationFrame(() => draw(queued.points, queued.forecasts));
      }
    });
    return chart;
  }

  function draw(points: ChartPoint[], forecasts: SavedForecast[]) {
    const active = ensure();
    if (!active) return;
    if (!ready) {
      pending = { points, forecasts };
      return;
    }

    const visible = points.slice(-spec.visibleCount);
    const closes = visible
      .filter((p) => p.close !== null && Number.isFinite(p.close))
      .map((p) => ({ x: p.time, y: p.close as number }))
      .sort((a, b) => a.x - b.x);
    const cones: Cone[] = conesForLatest(forecasts);

    const xs: number[] = [];
    for (const p of visible) if (Number.isFinite(p.time)) xs.push(p.time);
    for (const cone of cones) for (const pt of cone.points) xs.push(pt.x);
    let xMin = xs.length > 0 ? Math.min(...xs) : undefined;
    let xMax = xs.length > 0 ? Math.max(...xs) : undefined;
    // Always leave one empty slot past the last close for the cone to open into.
    const lastClose = closes.length > 0 ? closes[closes.length - 1].x : undefined;
    const lastCloseY = closes.length > 0 ? closes[closes.length - 1].y : undefined;
    if (lastClose !== undefined) {
      xMax = Math.max(xMax ?? lastClose, lastClose + spec.futureSlotMs);
    }
    // Keep clear space past the cone's tip so it never sits flush against the frame.
    const coneEnd = cones.length > 0 ? Math.max(...cones.flatMap((c) => c.points.map((pt) => pt.x))) : undefined;
    if (coneEnd !== undefined && xMax !== undefined) {
      xMax = Math.max(xMax, coneEnd + spec.futureSlotMs * 0.2);
    }
    if (xMin !== undefined && xMax !== undefined && xMax > xMin) {
      const pad = Math.max((xMax - xMin) * spec.xPadFraction, spec.futureSlotMs * 0.04);
      xMin -= pad;
      xMax += pad;
    }

    const ys: number[] = closes.map((c) => c.y);
    for (const cone of cones) for (const pt of cone.points) ys.push(pt.y[0], pt.y[1]);
    const mm = safeMinMax(ys);

    // The price the model actually anchored on. Drawn explicitly so the cone visibly
    // grows out of a real close rather than floating near the line.
    const latest = forecasts.length > 0 ? forecasts[forecasts.length - 1] : null;
    const anchorX = latest ? Date.parse(latest.forecast_time) : NaN;
    const anchorY = latest ? Number(latest.anchor_close) : NaN;
    const hasAnchor = spec.showAnchor && Number.isFinite(anchorX) && Number.isFinite(anchorY);

    // Cones first, then the anchor, then the close line, so the price stays legible.
    const series: ApexAxisChartSeries = [];
    for (const cone of cones) {
      series.push({ name: cone.label, type: "rangeArea", data: cone.points } as any);
    }
    // On the daily chart the line ends at midnight while the forecast anchored to a
    // more recent hourly close, so bridge the two rather than leaving the cone adrift.
    // Dashed, because that segment is real price movement the daily candles do not show.
    const anchorData =
      hasAnchor && lastClose !== undefined && lastCloseY !== undefined && lastClose < anchorX
        ? [
            { x: lastClose, y: lastCloseY },
            { x: anchorX, y: anchorY },
          ]
        : [{ x: anchorX, y: anchorY }];
    if (hasAnchor) {
      series.push({ name: "Anchor", type: "line", data: anchorData } as any);
    }
    series.push({ name: "Close", type: "line", data: closes } as any);
    const anchorIndex = hasAnchor ? series.length - 2 : -1;
    const closeIndex = series.length - 1;

    const markerStart = Math.max(0, closes.length - MARKER_COUNT);
    const markers = {
      size: 0,
      strokeColors: MARKER_RING,
      strokeWidth: 2,
      hover: { size: 7 },
      discrete: closes.slice(markerStart).map((_, k) => ({
        seriesIndex: closeIndex,
        dataPointIndex: markerStart + k,
        size: 5,
        fillColor: PRICE_LINE,
        strokeColor: MARKER_RING,
        strokeWidth: 2,
        shape: "circle",
      })) as any,
    };
    if (hasAnchor) {
      (markers.discrete as any[]).push({
        seriesIndex: anchorIndex,
        dataPointIndex: anchorData.length - 1,
        size: 6,
        fillColor: ANCHOR_DOT,
        strokeColor: MARKER_RING,
        strokeWidth: 2,
        shape: "circle",
      });
    }

    // Symmetric padding. The old fixed floor drop existed to lift a bare price line off
    // the bottom edge; the cone's lower bound now sits well below it, so that extra dead
    // space only shrank the thing we want to look at.
    const yPad = mm ? Math.max((mm.max - mm.min) * 0.08, 6) : 0;
    // Apex maps a yaxis ARRAY to series by index, so a single entry would bind these
    // bounds to series[0] -- a cone -- and let every other series scale itself. One
    // entry per series, sharing one scale, with labels drawn only once.
    const yaxis = series.map((_, i) => ({
      ...(mm ? { min: mm.min - yPad, max: mm.max + yPad, forceNiceScale: false } : {}),
      decimalsInFloat: 2,
      tickAmount: spec.tickAmount,
      show: i === 0,
      labels: { formatter: formatYLabel },
    }));

    // Price at each cone's far edge, so the predicted zone is readable off the chart
    // rather than inferred from the axis. Anchored at the tip and drawn leftwards into
    // the cone, which keeps them inside the frame on both time scales.
    const edgeLabels = cones.flatMap((cone) => {
      const tip = cone.points[cone.points.length - 1];
      if (!tip) return [];
      return [
        { x: tip.x, y: tip.y[1], color: cone.color, above: true },
        { x: tip.x, y: tip.y[0], color: cone.color, above: false },
      ];
    });

    const nextOptions: ApexCharts.ApexOptions = {
      annotations: {
        points: edgeLabels.map((edge) => ({
          x: edge.x,
          y: edge.y,
          marker: { size: 0 },
          label: {
            text: formatPrice(edge.y),
            borderColor: edge.color,
            borderWidth: 1,
            borderRadius: 3,
            textAnchor: "end",
            offsetX: -6,
            offsetY: edge.above ? 0 : 26,
            style: {
              background: PANEL_BG,
              color: edge.color,
              fontSize: "11px",
              padding: { left: 6, right: 6, top: 3, bottom: 3 },
            },
          },
        })) as any,
      },
      colors: [...cones.map((c) => c.color), ...(hasAnchor ? [PRICE_LINE] : []), PRICE_LINE],
      stroke: {
        curve: "straight",
        width: [...cones.map(() => 1), ...(hasAnchor ? [2] : []), 2],
        dashArray: [...cones.map(() => 0), ...(hasAnchor ? [5] : []), 0],
      },
      fill: { type: "solid", opacity: [...cones.map((c) => c.fillOpacity), ...(hasAnchor ? [1] : []), 1] },
      markers,
      tooltip: { shared: false, intersect: false, followCursor: false, enabledOnSeries: hasAnchor ? [anchorIndex, closeIndex] : [closeIndex] },
      xaxis: {
        min: xMin,
        max: xMax,
        type: "datetime",
        labels: { datetimeUTC: false },
        axisBorder: { show: false },
        axisTicks: { show: false },
      },
      yaxis,
    };

    void active
      .updateSeries(series as any, false)
      .then(() => active.updateOptions(nextOptions, true, false))
      // Re-apply markers after the full render; Apex otherwise drops early marker paints.
      .then(() => active.updateOptions({ markers }, false, false));
  }

  return { draw };
}
