"""Tests for src/Logs.py — the SQLite forecast store, against a temp database file."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from src.Logs import (
    delete_forecasts_older_than,
    init_forecasts_db,
    insert_fit,
    insert_forecast_error,
    keep_latest_n_forecast_errors,
    read_forecasts,
    read_latest_forecast_errors,
    upsert_forecast,
)
from src.models.Forecast import Forecast

SYMBOL = "BTC/USDT"
SERIES = "10m_4h"


@pytest.fixture
def db_path(tmp_path):
    """A fresh initialised database per test."""
    path = str(tmp_path / "data" / "forecasts.db")
    init_forecasts_db(path)
    return path


def make_forecast(forecast_time="2026-08-26 12:00:00", sigma=0.002, **overrides):
    """A valid Forecast; forecast_time is UTC and target_time sits one hour after it."""
    ft = pd.Timestamp(forecast_time)
    if ft.tz is None:
        ft = ft.tz_localize("UTC")
    fields = {
        "symbol": SYMBOL,
        "series": SERIES,
        "forecast_time": ft,
        "target_time": ft + pd.Timedelta(hours=1),
        "anchor_close": 100_000.0,
        "sigma": sigma,
        "low": 99_000.0,
        "high": 101_000.0,
        "baseline_forecast": 0.003,
    }
    fields.update(overrides)
    return Forecast(**fields)


def test_forecast_rejects_invalid_state():
    """The dataclass refuses a negative sigma, an inverted band, and a target before the anchor."""
    with pytest.raises(ValueError):
        make_forecast(sigma=-0.001)
    with pytest.raises(ValueError):
        make_forecast(low=102_000.0, high=101_000.0)
    with pytest.raises(ValueError):
        ft = pd.Timestamp("2026-08-26 12:00:00", tz="UTC")
        make_forecast(target_time=ft)  # equal to forecast_time — not after it


def test_upsert_and_read_roundtrip(db_path):
    """Rows written out of order come back in ascending forecast_time with values intact."""
    id_late = upsert_forecast(db_path=db_path, forecast=make_forecast("2026-08-26 12:10:00", sigma=0.002))
    id_early = upsert_forecast(db_path=db_path, forecast=make_forecast("2026-08-26 12:00:00", sigma=0.001))
    assert id_late != id_early

    out = read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES)
    assert out["sigma"].tolist() == [0.001, 0.002]
    assert out["forecast_time"].tolist() == sorted(out["forecast_time"].tolist())
    assert out["anchor_close"].tolist() == [100_000.0, 100_000.0]


def test_upsert_conflict_updates_in_place(db_path):
    """A second write to the same (symbol, series, forecast_time) replaces the row, not adds one."""
    first_id = upsert_forecast(db_path=db_path, forecast=make_forecast(sigma=0.001))
    second_id = upsert_forecast(db_path=db_path, forecast=make_forecast(sigma=0.009))

    out = read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES)
    assert len(out) == 1
    assert out["sigma"].iloc[0] == 0.009
    # ON CONFLICT DO UPDATE keeps the row, so the id is stable across the overwrite.
    assert second_id == first_id


def test_series_are_isolated(db_path):
    """Reads only see their own (symbol, series) pair."""
    upsert_forecast(db_path=db_path, forecast=make_forecast(sigma=0.001))
    upsert_forecast(db_path=db_path, forecast=make_forecast(sigma=0.5, symbol="ETH/USDT"))
    upsert_forecast(db_path=db_path, forecast=make_forecast(sigma=0.7, series="10s"))

    assert read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES)["sigma"].tolist() == [0.001]
    assert read_forecasts(db_path=db_path, symbol="ETH/USDT", series=SERIES)["sigma"].tolist() == [0.5]
    assert read_forecasts(db_path=db_path, symbol=SYMBOL, series="10s")["sigma"].tolist() == [0.7]


def test_read_forecasts_limit_and_order(db_path):
    """limit + newest_first return the N most recent rows, newest first."""
    for minute, sigma in [("12:00", 0.001), ("12:10", 0.002), ("12:20", 0.003)]:
        upsert_forecast(db_path=db_path, forecast=make_forecast(f"2026-08-26 {minute}:00", sigma=sigma))

    out = read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES, limit=2, newest_first=True)
    assert out["sigma"].tolist() == [0.003, 0.002]


def test_fit_id_links_forecast_to_fit(db_path):
    """A recorded fit's id survives the forecast write/read roundtrip."""
    fit_id = insert_fit(
        db_path=db_path,
        symbol=SYMBOL,
        series=SERIES,
        mu=0.01,
        omega=0.02,
        alpha=0.1,
        beta=0.85,
        n_obs=300,
        converged=True,
    )
    assert isinstance(fit_id, int)

    upsert_forecast(db_path=db_path, forecast=make_forecast(fit_id=fit_id))
    out = read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES)
    assert out["fit_id"].tolist() == [fit_id]


def test_delete_forecasts_older_than(db_path):
    """Age-based retention deletes only rows past the cutoff and reports the count."""
    now = datetime.now(timezone.utc)
    upsert_forecast(db_path=db_path, forecast=make_forecast(now - timedelta(days=40)))
    upsert_forecast(db_path=db_path, forecast=make_forecast(now - timedelta(days=1)))

    assert delete_forecasts_older_than(db_path=db_path, symbol=SYMBOL, series=SERIES, days=30) == 1
    assert len(read_forecasts(db_path=db_path, symbol=SYMBOL, series=SERIES)) == 1


def test_legacy_forecasts_table_is_archived(tmp_path):
    """A pre-Forecast table in the old shape is renamed to forecasts_v1, not migrated or dropped."""
    path = str(tmp_path / "forecasts.db")
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE forecasts (timestamp TEXT, garch_forecast REAL)")
        conn.execute("INSERT INTO forecasts VALUES ('2026-01-01T00:00:00+00:00', 0.002)")

    assert init_forecasts_db(path) == "forecasts_v1"

    with sqlite3.connect(path) as conn:
        old = conn.execute("SELECT garch_forecast FROM forecasts_v1").fetchall()
        assert old == [(0.002,)]
        # The new table exists, is empty, and has the new shape.
        cols = {row[1] for row in conn.execute("PRAGMA table_info(forecasts)")}
        assert "anchor_close" in cols and "garch_forecast" not in cols
        assert conn.execute("SELECT COUNT(*) FROM forecasts").fetchone() == (0,)

    # A second init finds no legacy shape and archives nothing.
    assert init_forecasts_db(path) is None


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
