"""Tests for src/models/LiveGarchModel.py — the GARCH(1,1) variance recursion and horizon sum.

The recursion tests set the fitted parameters by hand rather than fitting, so every
expected value is computable on paper. Returns enter the model as percentages
(log_returns × 100), and the forecast comes back divided by 100 — the tests state both
sides of that scaling explicitly. One smoke test exercises the real `arch` fit.
"""

import numpy as np
import pandas as pd
import pytest

from src.models.LiveGarchModel import LiveGarchModel

T0 = pd.Timestamp("2026-08-26 12:00:00", tz="UTC")


def make_model(mu=0.0, omega=1.0, alpha=0.1, beta=0.8, last_variance=2.0, last_ts=T0):
    """A model with hand-picked parameters, as if already fitted, in pct² variance units."""
    model = LiveGarchModel(label="test")
    model.mu = mu
    model.omega = omega
    model.alpha = alpha
    model.beta = beta
    model.last_variance = last_variance
    model.last_ts = last_ts
    model.n_obs = 300
    model.converged = True
    return model


def bars(*times_and_returns):
    """A dataframe of (timestamp, log_returns) rows, timestamps in UTC."""
    return pd.DataFrame(
        {
            "timestamp": [pd.Timestamp(t, tz="UTC") for t, _ in times_and_returns],
            "log_returns": [r for _, r in times_and_returns],
        }
    )


def test_single_bar_recursion_on_paper():
    """One new bar: v' = omega + alpha·(100r − mu)² + beta·v, and the state advances."""
    model = make_model()
    df = bars(("2026-08-26 12:10:00", 0.03))  # 3% in the model's pct units

    forecast = model.update_forecast(df, horizon_steps=1)

    # v' = 1 + 0.1·3² + 0.8·2 = 3.5; horizon of one step is just v'.
    assert model.last_variance == pytest.approx(3.5)
    assert model.last_ts == pd.Timestamp("2026-08-26 12:10:00", tz="UTC")
    assert forecast == pytest.approx(np.sqrt(3.5) / 100)


def test_mu_offsets_the_shock():
    """A return equal to mu is no shock: epsilon = 0, so only omega and beta·v remain."""
    model = make_model(mu=3.0)
    df = bars(("2026-08-26 12:10:00", 0.03))  # 100·0.03 − 3.0 = 0

    model.update_forecast(df, horizon_steps=1)

    assert model.last_variance == pytest.approx(1.0 + 0.8 * 2.0)


def test_two_bars_apply_in_order():
    """Two new bars chain the recursion: the second step starts from the first's variance."""
    model = make_model()
    df = bars(("2026-08-26 12:10:00", 0.03), ("2026-08-26 12:20:00", -0.01))

    model.update_forecast(df, horizon_steps=1)

    # Step 1: 1 + 0.1·9 + 0.8·2 = 3.5.  Step 2: 1 + 0.1·1 + 0.8·3.5 = 3.9.
    assert model.last_variance == pytest.approx(3.9)
    assert model.last_ts == pd.Timestamp("2026-08-26 12:20:00", tz="UTC")


def test_old_and_nan_bars_are_ignored():
    """Bars at or before last_ts, and NaN returns, leave the state untouched."""
    model = make_model()
    df = bars(
        ("2026-08-26 11:50:00", 0.5),  # before last_ts
        ("2026-08-26 12:00:00", 0.5),  # exactly last_ts — not newer
        ("2026-08-26 12:10:00", float("nan")),  # newer but NaN
    )

    forecast = model.update_forecast(df, horizon_steps=1)

    assert model.last_variance == pytest.approx(2.0)
    assert model.last_ts == T0
    assert forecast == pytest.approx(np.sqrt(2.0) / 100)


def test_horizon_sums_projected_variances():
    """The h-step forecast is the sum of projected variances, each decayed by alpha+beta."""
    model = make_model()
    df = bars(("2026-08-26 12:10:00", 0.03))  # leaves v = 3.5, persistence 0.9

    forecast = model.update_forecast(df, horizon_steps=2)

    # total = 3.5 + (1 + 0.9·3.5) = 7.65
    assert forecast == pytest.approx(np.sqrt(7.65) / 100)


def test_params_reports_the_fit():
    """params() returns the six fields the fits table records."""
    model = make_model()
    assert model.params() == {
        "mu": 0.0,
        "omega": 1.0,
        "alpha": 0.1,
        "beta": 0.8,
        "n_obs": 300,
        "converged": True,
    }


def test_recalibrate_smoke_on_synthetic_bars():
    """The real arch fit on 300 seeded bars yields finite parameters and a usable forecast."""
    rng = np.random.default_rng(0)
    times = pd.date_range("2026-08-26", periods=300, freq="10min", tz="UTC")
    df = pd.DataFrame({"timestamp": times, "log_returns": rng.normal(0.0, 0.01, size=300)})

    model = LiveGarchModel(label="smoke")
    # An unfitted model recalibrates itself on first use.
    forecast = model.update_forecast(df, horizon_steps=6)

    params = model.params()
    assert all(np.isfinite(params[k]) for k in ("mu", "omega", "alpha", "beta"))
    assert params["n_obs"] == 300
    assert isinstance(params["converged"], bool)
    assert model.last_variance > 0
    assert model.last_ts == times[-1]
    assert np.isfinite(forecast) and forecast > 0
