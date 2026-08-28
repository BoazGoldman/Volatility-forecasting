"""Registry of the forecast series this project publishes.

Single source of truth for the loop (what to run), the API (what callers may ask for)
and the payload builder (what metadata to report). It lives here rather than in
`main.py` because the API needs it too, and an API importing from the loop's entrypoint
would be backwards.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SeriesTemplate:
    """Everything that distinguishes one forecast series from another."""

    key: str
    source_timeframe: str
    horizon_steps: int
    # Binance caps kline requests at 1000 regardless of what is asked for, so this is
    # the real window: ~3.5 days of 5m bars, ~42 days of hourly.
    fit_limit: int
    cadence_seconds: int
    refit_interval_seconds: int
    export_rows: int
    json_basename: str
    daily_at_utc_midnight: bool = False


SERIES: tuple[SeriesTemplate, ...] = (
    SeriesTemplate(
        key="10m_4h",
        source_timeframe="5m",
        horizon_steps=48,
        fit_limit=1000,
        cadence_seconds=600,
        refit_interval_seconds=8 * 3600,
        # 144 rows is 24h of chart. Retention in the database is far longer -- what we
        # keep and what we publish are deliberately different numbers.
        export_rows=144,
        json_basename="forecasts_4h",
    ),
    SeriesTemplate(
        key="1h_24h_at_00utc",
        source_timeframe="1h",
        horizon_steps=24,
        fit_limit=1000,
        cadence_seconds=86400,
        refit_interval_seconds=86400,
        export_rows=120,
        json_basename="forecasts_24h",
        daily_at_utc_midnight=True,
    ),
)

_BY_KEY = {series.key: series for series in SERIES}


def all_series() -> tuple[SeriesTemplate, ...]:
    return SERIES


def keys() -> tuple[str, ...]:
    return tuple(series.key for series in SERIES)


def by_key(key: str | None) -> SeriesTemplate | None:
    """Look up a series by key. Returns None for anything unregistered, so callers can
    reject a typo rather than quietly serving an empty list.
    """
    if not key:
        return None
    return _BY_KEY.get(key.strip())
