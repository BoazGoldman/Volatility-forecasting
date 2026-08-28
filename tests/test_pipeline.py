"""Tests for the network-free part of src/TestPipeline.py — the 1s→10s OHLCV aggregation."""

import pandas as pd

from src.TestPipeline import ohlcv_1s_to_10s


def make_1s_bars(start, closes):
    """1s bars from `start`, with open/high/low derived from close so the aggregate is checkable."""
    n = len(closes)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(start, periods=n, freq="1s", tz="UTC"),
            "open": [c - 0.5 for c in closes],
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
            "volume": [1.0] * n,
        }
    )


def test_aggregates_right_closed_right_labelled():
    """Bars in (12:00:00, 12:00:10] collapse into one bar labelled 12:00:10."""
    # Timestamps 12:00:01 .. 12:00:10 — exactly one full bucket.
    closes = [float(100 + i) for i in range(10)]
    bars = ohlcv_1s_to_10s(make_1s_bars("2026-08-26 12:00:01", closes))

    assert len(bars) == 1
    assert bars["timestamp"].iloc[0] == pd.Timestamp("2026-08-26 12:00:10", tz="UTC")
    assert bars["open"].iloc[0] == 100 - 0.5  # first bar's open
    assert bars["close"].iloc[0] == 109.0  # last bar's close
    assert bars["high"].iloc[0] == 109 + 1.0  # max high
    assert bars["low"].iloc[0] == 100 - 1.0  # min low
    assert bars["volume"].iloc[0] == 10.0  # summed


def test_splits_across_bucket_boundary():
    """Twelve seconds of bars produce two buckets, split at the 10s boundary."""
    closes = [float(i) for i in range(1, 13)]
    bars = ohlcv_1s_to_10s(make_1s_bars("2026-08-26 12:00:01", closes))

    assert len(bars) == 2
    assert bars["timestamp"].tolist() == [
        pd.Timestamp("2026-08-26 12:00:10", tz="UTC"),
        pd.Timestamp("2026-08-26 12:00:20", tz="UTC"),
    ]
    assert bars["volume"].tolist() == [10.0, 2.0]
    assert bars["close"].tolist() == [10.0, 12.0]


def test_unsorted_input_is_handled():
    """Out-of-order 1s bars aggregate identically to sorted ones."""
    df = make_1s_bars("2026-08-26 12:00:01", [float(100 + i) for i in range(10)])
    shuffled = df.sample(frac=1.0, random_state=0)
    assert ohlcv_1s_to_10s(shuffled).equals(ohlcv_1s_to_10s(df))


def test_empty_input_returns_empty_copy():
    """An empty frame passes through as an (independent) empty frame."""
    empty = pd.DataFrame({"timestamp": [], "open": [], "high": [], "low": [], "close": [], "volume": []})
    out = ohlcv_1s_to_10s(empty)
    assert out.empty
    assert out is not empty
