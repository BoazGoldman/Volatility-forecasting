"""Tests for src/features.py — log returns, pair spread, and the k/h lookup tables."""

import numpy as np
import pandas as pd
import pytest

from src.features import add_log_returns, h_cal, k_cal, pair_log_returns, two_coins_spread


def make_close_df(closes):
    """Build a minimal OHLCV-ish frame with a timestamp and close column."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=len(closes), freq="1D", tz="UTC"),
            "close": closes,
        }
    )


def test_add_log_returns_values():
    """log_returns is ln(close_t / close_{t-1})."""
    df = add_log_returns(make_close_df([100.0, 110.0, 99.0]))
    expected = [np.log(110.0 / 100.0), np.log(99.0 / 110.0)]
    assert np.allclose(df["log_returns"].tolist(), expected)


def test_add_log_returns_drops_first_row():
    """The first row has no prior close, so it is dropped rather than kept as NaN."""
    df = add_log_returns(make_close_df([100.0, 110.0, 99.0]))
    assert len(df) == 2
    assert not df["log_returns"].isna().any()


def test_add_log_returns_does_not_mutate_input():
    """The function copies; the caller's frame gains no column."""
    original = make_close_df([100.0, 110.0])
    add_log_returns(original)
    assert "log_returns" not in original.columns


def test_two_coins_spread_inner_join_and_log_diff():
    """Spread is ln(close_1) - ln(close_2) on the timestamps both series share."""
    ts = pd.date_range("2026-01-01", periods=3, freq="1min", tz="UTC")
    df1 = pd.DataFrame({"timestamp": ts, "close": [100.0, 200.0, 400.0]})
    # Second series misses the middle timestamp — inner join must drop it.
    df2 = pd.DataFrame({"timestamp": ts[[0, 2]], "close": [50.0, 100.0]})

    merged = two_coins_spread(df1, df2)

    assert len(merged) == 2
    assert np.allclose(merged["two_coins_spread"], [np.log(100.0 / 50.0), np.log(400.0 / 100.0)])


def test_pair_log_returns_both_columns():
    """Each leg gets its own log-return column and the seed row is dropped."""
    ts = pd.date_range("2026-01-01", periods=3, freq="1min", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "close_1": [100.0, 110.0, 121.0],
            "close_2": [50.0, 55.0, 60.5],
        }
    )
    out = pair_log_returns(df)
    assert len(out) == 2
    assert np.allclose(out["log_returns1"], np.log(1.1))
    assert np.allclose(out["log_returns2"], np.log(1.1))


def test_k_and_h_lookup_tables():
    """k_cal and h_cal return the documented grid values by index."""
    assert [k_cal(i) for i in range(3)] == [0.25, 0.5, 0.75]
    assert [h_cal(i) for i in range(5)] == [2.0, 3.0, 4.0, 5.0, 6.0]


def test_k_cal_out_of_range_raises():
    """An index outside the grid is a bug in the caller and must not pass silently."""
    with pytest.raises(IndexError):
        k_cal(3)
