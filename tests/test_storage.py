"""Tests for src/storage.py — the SQLite forecast store, against a temp database file."""

import pandas as pd
import pytest

from src.storage import (
    init_forecasts_db,
    insert_forecast_error,
    keep_latest_n_forecast_errors,
    keep_latest_n_forecasts,
    keep_only_timestamps,
    read_forecast_at,
    read_forecasts,
    read_latest_forecast_errors,
    read_selected_forecasts,
    upsert_forecasts,
)

SYMBOL = "BTC/USDT"
TIMEFRAME = "10s"


@pytest.fixture
def db_path(tmp_path):
    """A fresh initialised database per test."""
    path = str(tmp_path / "data" / "forecasts.db")
    init_forecasts_db(path)
    return path


def forecast_df(times_and_values):
    """Forecast frame from (iso-timestamp, value) pairs."""
    return pd.DataFrame(
        {
            "timestamp": [pd.Timestamp(t, tz="UTC") for t, _ in times_and_values],
            "garch_forecast": [v for _, v in times_and_values],
        }
    )


def test_upsert_and_read_roundtrip(db_path):
    """Rows written come back in ascending time order with their values intact."""
    written = upsert_forecasts(
        forecast_df([("2026-08-26 12:00:10", 0.002), ("2026-08-26 12:00:00", 0.001)]),
        db_path,
        SYMBOL,
        TIMEFRAME,
    )
    assert written == 2

    out = read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)
    assert out["garch_forecast"].tolist() == [0.001, 0.002]
    assert out["timestamp"].tolist() == sorted(out["timestamp"].tolist())


def test_upsert_skips_bad_rows_and_empty_frame(db_path):
    """NaN values and unparseable timestamps are dropped; an empty frame writes nothing."""
    df = forecast_df([("2026-08-26 12:00:00", 0.001)])
    bad = pd.DataFrame({"timestamp": [pd.NaT, "not a date"], "garch_forecast": [0.5, float("nan")]})
    combined = pd.concat([df, bad], ignore_index=True)

    assert upsert_forecasts(combined, db_path, SYMBOL, TIMEFRAME) == 1
    assert upsert_forecasts(pd.DataFrame(), db_path, SYMBOL, TIMEFRAME) == 0
    assert len(read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)) == 1


def test_upsert_conflict_updates_value(db_path):
    """A second write to the same (symbol, timeframe, time) replaces the value, not adds a row."""
    upsert_forecasts(forecast_df([("2026-08-26 12:00:00", 0.001)]), db_path, SYMBOL, TIMEFRAME)
    upsert_forecasts(forecast_df([("2026-08-26 12:00:00", 0.009)]), db_path, SYMBOL, TIMEFRAME)

    out = read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)
    assert len(out) == 1
    assert out["garch_forecast"].iloc[0] == 0.009


def test_series_are_isolated_by_symbol_and_timeframe(db_path):
    """Reads only see their own (symbol, timeframe) series."""
    upsert_forecasts(forecast_df([("2026-08-26 12:00:00", 0.001)]), db_path, SYMBOL, TIMEFRAME)
    upsert_forecasts(forecast_df([("2026-08-26 12:00:00", 0.5)]), db_path, "ETH/USDT", TIMEFRAME)

    assert read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)["garch_forecast"].tolist() == [0.001]
    assert read_selected_forecasts(db_path, "ETH/USDT", TIMEFRAME)["garch_forecast"].tolist() == [0.5]


def test_read_forecasts_limit_and_order(db_path):
    """limit + newest_first return the N most recent rows, newest first."""
    upsert_forecasts(
        forecast_df(
            [
                ("2026-08-26 12:00:00", 0.001),
                ("2026-08-26 12:00:10", 0.002),
                ("2026-08-26 12:00:20", 0.003),
            ]
        ),
        db_path,
        SYMBOL,
        TIMEFRAME,
    )
    out = read_forecasts(db_path=db_path, symbol=SYMBOL, timeframe=TIMEFRAME, limit=2, newest_first=True)
    assert out["garch_forecast"].tolist() == [0.003, 0.002]


def test_read_forecast_at(db_path):
    """Exact-time lookup returns the value, and None when the row is absent."""
    ts = pd.Timestamp("2026-08-26 12:00:00", tz="UTC").isoformat()
    upsert_forecasts(forecast_df([("2026-08-26 12:00:00", 0.004)]), db_path, SYMBOL, TIMEFRAME)

    assert read_forecast_at(
        db_path=db_path, symbol=SYMBOL, timeframe=TIMEFRAME, forecast_time_iso=ts
    ) == pytest.approx(0.004)
    assert (
        read_forecast_at(
            db_path=db_path, symbol=SYMBOL, timeframe=TIMEFRAME, forecast_time_iso="2000-01-01T00:00:00+00:00"
        )
        is None
    )


def test_keep_latest_n_forecasts(db_path):
    """Retention keeps the N newest rows and reports how many were deleted."""
    upsert_forecasts(
        forecast_df(
            [
                ("2026-08-26 12:00:00", 0.001),
                ("2026-08-26 12:00:10", 0.002),
                ("2026-08-26 12:00:20", 0.003),
            ]
        ),
        db_path,
        SYMBOL,
        TIMEFRAME,
    )
    deleted = keep_latest_n_forecasts(db_path, SYMBOL, TIMEFRAME, n=2)
    assert deleted == 1
    assert read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)["garch_forecast"].tolist() == [0.002, 0.003]
    # n < 1 is a no-op by contract.
    assert keep_latest_n_forecasts(db_path, SYMBOL, TIMEFRAME, n=0) == 0


def test_keep_only_timestamps(db_path):
    """Pruning to a timestamp whitelist deletes everything else; an empty list deletes all."""
    keep_ts = pd.Timestamp("2026-08-26 12:00:10", tz="UTC").isoformat()
    upsert_forecasts(
        forecast_df([("2026-08-26 12:00:00", 0.001), ("2026-08-26 12:00:10", 0.002)]),
        db_path,
        SYMBOL,
        TIMEFRAME,
    )

    assert keep_only_timestamps(db_path, SYMBOL, TIMEFRAME, [keep_ts]) == 1
    assert read_selected_forecasts(db_path, SYMBOL, TIMEFRAME)["garch_forecast"].tolist() == [0.002]
    assert keep_only_timestamps(db_path, SYMBOL, TIMEFRAME, []) == 1
    assert read_selected_forecasts(db_path, SYMBOL, TIMEFRAME).empty


def test_forecast_errors_roundtrip_and_retention(db_path):
    """Error events upsert on their key, read newest-first, and honour retention."""
    for i, minute in enumerate(["12:00", "12:01", "12:02"]):
        insert_forecast_error(
            db_path=db_path,
            symbol=SYMBOL,
            series="10s",
            event_time_iso=f"2026-08-26T{minute}:00+00:00",
            anchor_price=100.0 + i,
            actual_price=101.0 + i,
            sigma=0.002,
            low=99.0,
            high=102.0,
            outside_frac=0.1,
            side="high",
        )

    out = read_latest_forecast_errors(db_path=db_path, symbol=SYMBOL, series="10s", limit=30)
    assert len(out) == 3
    assert out["event_time"].iloc[0] == "2026-08-26T12:02:00+00:00"

    # Re-inserting an existing event updates it in place.
    insert_forecast_error(
        db_path=db_path,
        symbol=SYMBOL,
        series="10s",
        event_time_iso="2026-08-26T12:02:00+00:00",
        anchor_price=500.0,
        actual_price=None,
        sigma=None,
        low=None,
        high=None,
        outside_frac=None,
        side=None,
    )
    out = read_latest_forecast_errors(db_path=db_path, symbol=SYMBOL, series="10s", limit=30)
    assert len(out) == 3
    assert out["anchor_price"].iloc[0] == 500.0

    assert keep_latest_n_forecast_errors(db_path=db_path, symbol=SYMBOL, series="10s", n=1) == 2
    out = read_latest_forecast_errors(db_path=db_path, symbol=SYMBOL, series="10s", limit=30)
    assert out["event_time"].tolist() == ["2026-08-26T12:02:00+00:00"]
