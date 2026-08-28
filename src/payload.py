"""The one public shape of a forecast series.

Both the loop's static export and the API's `/forecasts` response are built here, so the
two cannot drift apart. That matters because the frontend treats the exported file as a
straight fallback for the endpoint -- identical shapes mean one parser and a genuine
drop-in, rather than two code paths that agree only by discipline.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from src.series import SeriesTemplate


def forecasts_payload(
    df: pd.DataFrame, *, symbol: str, series: SeriesTemplate
) -> dict:
    """Rows are always returned oldest-first, the order a chart draws in."""
    rows = df.sort_values("forecast_time") if not df.empty else df
    return {
        "symbol": symbol,
        "series": series.key,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source_timeframe": series.source_timeframe,
        "horizon_steps": series.horizon_steps,
        "cadence_seconds": series.cadence_seconds,
        "forecasts": [
            {
                "forecast_time": row.forecast_time,
                "target_time": row.target_time,
                "anchor_close": float(row.anchor_close),
                "sigma": float(row.sigma),
                "low": float(row.low),
                "high": float(row.high),
                "baseline": float(row.baseline_forecast),
            }
            for row in rows.itertuples()
        ],
    }
