"""Tests for src/evaluation.py — the forecast-vs-realized error table."""

import numpy as np
import pandas as pd

from src.evaluation import error_calculation


def make_eval_input():
    """Four bars with known returns and constant forecasts, enough to check the shifts."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=4, freq="1h", tz="UTC"),
            "log_returns": [0.01, -0.02, 0.03, -0.01],
            "garch_forecast": [0.015, 0.015, 0.015, 0.015],
            "baseline_forecast": [0.02, 0.02, 0.02, 0.02],
        }
    )


def test_error_calculation_window_one():
    """With window_step=1 the realized volatility is |next return| and errors are plain abs diffs."""
    out = error_calculation(make_eval_input(), window_step=1, target_shift_steps=1)

    # actual_volatility at row t is |log_return| of row t+1; the last row has no t+1 and is dropped.
    assert len(out) == 3
    assert np.allclose(out["actual_volatility"], [0.02, 0.03, 0.01])
    assert np.allclose(out["garch_error"], [0.005, 0.015, 0.005])
    assert np.allclose(out["baseline_error"], [0.0, 0.01, 0.01])


def test_error_calculation_columns():
    """The output carries exactly the six columns the dashboards read."""
    out = error_calculation(make_eval_input(), window_step=1, target_shift_steps=1)
    assert list(out.columns) == [
        "timestamp",
        "baseline_forecast",
        "actual_volatility",
        "garch_forecast",
        "garch_error",
        "baseline_error",
    ]


def test_error_calculation_rolling_window():
    """With window_step=2 the realized variance sums two squared returns before the shift."""
    out = error_calculation(make_eval_input(), window_step=2, target_shift_steps=1)

    # actual_volatility at row t is the two-return realized window ending at row t+1,
    # so even row 0 gets a value and only the final row is dropped.
    expected = [
        0.01**2 + 0.02**2,  # windows ending at rows 1, 2, 3
        0.02**2 + 0.03**2,
        0.03**2 + 0.01**2,
    ]
    assert np.allclose(out["actual_volatility"], np.sqrt(expected))


def test_error_calculation_does_not_mutate_input():
    """The caller's frame gains no derived columns."""
    df = make_eval_input()
    error_calculation(df, window_step=1, target_shift_steps=1)
    assert "garch_error" not in df.columns
