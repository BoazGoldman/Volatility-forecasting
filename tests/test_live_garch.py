"""Tests for src/live_garch.py — the GJR-GARCH recursion, horizons, time floors, and bar returns.

The recursion tests drive LiveGarch11 with hand-picked parameters rather than a fitted model,
so every expected value is computable on paper. One smoke test exercises the real `arch` fit.
"""

from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from src.live_garch import (
    LiveGarch11,
    floor_dt_to_step,
    latest_closed_10s_return_pct,
    next_10s_boundary_utc,
)


def make_model(**overrides):
    """LiveGarch11 with simple round-number parameters (percent^2 variance units)."""
    params = dict(mu=0.0, omega=1.0, alpha=0.1, gamma=0.2, beta=0.5, h_t=4.0)
    params.update(overrides)
    return LiveGarch11(**params)


# ---------------------------------------------------------------- update_with_return_pct


def test_update_positive_return_excludes_gamma():
    """A positive shock uses omega + alpha*eps^2 + beta*h only — no asymmetry term."""
    m = make_model()
    sigma = m.update_with_return_pct(2.0)
    h_expected = 1.0 + 0.1 * 4.0 + 0.5 * 4.0  # 3.4
    assert m.h_t == pytest.approx(h_expected)
    assert sigma == pytest.approx(np.sqrt(h_expected) / 100.0)


def test_update_negative_return_includes_gamma():
    """A negative shock of the same size adds gamma*eps^2 — the GJR asymmetry."""
    m = make_model()
    sigma = m.update_with_return_pct(-2.0)
    h_expected = 1.0 + 0.1 * 4.0 + 0.2 * 4.0 + 0.5 * 4.0  # 4.2
    assert m.h_t == pytest.approx(h_expected)
    assert sigma == pytest.approx(np.sqrt(h_expected) / 100.0)


def test_update_uses_mu_not_raw_return():
    """The shock is the return minus mu, so a return equal to mu is a zero shock."""
    m = make_model(mu=1.5)
    m.update_with_return_pct(1.5)
    assert m.h_t == pytest.approx(1.0 + 0.5 * 4.0)  # omega + beta*h only


def test_update_unstable_returns_nan_and_keeps_state():
    """A non-positive next variance yields NaN and must not corrupt h_t."""
    m = make_model(omega=-10.0, alpha=0.0, gamma=0.0, beta=0.0)
    sigma = m.update_with_return_pct(0.0)
    assert np.isnan(sigma)
    assert m.h_t == 4.0


# ---------------------------------------------------------------- sigma_horizon


def test_sigma_horizon_one_is_current_state():
    """Horizon 1 is just sqrt(h_t)/100 with no forward recursion."""
    m = make_model()
    assert m.sigma_horizon(1) == pytest.approx(np.sqrt(4.0) / 100.0)


def test_sigma_horizon_aggregates_step_variances():
    """Horizon n sums the forward variance path h, omega+phi*h, ... and takes one sqrt."""
    m = make_model()
    phi = 0.1 + 0.5 + 0.5 * 0.2  # alpha + beta + 0.5*gamma = 0.7
    h1 = 4.0
    h2 = 1.0 + phi * h1
    h3 = 1.0 + phi * h2
    assert m.sigma_horizon(3) == pytest.approx(np.sqrt(h1 + h2 + h3) / 100.0)


def test_sigma_horizon_invalid_inputs_return_nan():
    """Horizon < 1 and a broken state both answer NaN rather than raising mid-loop."""
    assert np.isnan(make_model().sigma_horizon(0))
    assert np.isnan(make_model(h_t=-1.0).sigma_horizon(5))
    assert np.isnan(make_model(h_t=float("nan")).sigma_horizon(1))


# ---------------------------------------------------------------- time helpers


def test_floor_dt_to_step_floors_to_bucket():
    """12:34:56.7 floored to 10s is 12:34:50."""
    dt = datetime(2026, 8, 26, 12, 34, 56, 700000, tzinfo=timezone.utc)
    assert floor_dt_to_step(dt, 10) == datetime(2026, 8, 26, 12, 34, 50, tzinfo=timezone.utc)


def test_floor_dt_to_step_rejects_naive_and_bad_step():
    """A naive datetime or a non-positive step is a caller bug and raises."""
    with pytest.raises(ValueError):
        floor_dt_to_step(datetime(2026, 8, 26, 12, 0, 0), 10)
    with pytest.raises(ValueError):
        floor_dt_to_step(datetime(2026, 8, 26, tzinfo=timezone.utc), 0)


def test_next_10s_boundary():
    """Mid-bucket rounds up to the bucket end; an exact boundary moves to the next one."""
    mid = datetime(2026, 8, 26, 12, 0, 3, tzinfo=timezone.utc)
    assert next_10s_boundary_utc(mid) == datetime(2026, 8, 26, 12, 0, 10, tzinfo=timezone.utc)
    exact = datetime(2026, 8, 26, 12, 0, 0, tzinfo=timezone.utc)
    assert next_10s_boundary_utc(exact) == datetime(2026, 8, 26, 12, 0, 10, tzinfo=timezone.utc)


# ---------------------------------------------------------------- latest_closed_10s_return_pct


def make_bars(end_times_and_closes):
    """Bars frame from (iso-timestamp, close) pairs."""
    return pd.DataFrame(
        {
            "timestamp": [pd.Timestamp(t, tz="UTC") for t, _ in end_times_and_closes],
            "close": [c for _, c in end_times_and_closes],
        }
    )


def test_return_pct_exact_bar_match():
    """With both bars present, the return is ln(close_t/close_prev)*100 against the -10s bar."""
    bars = make_bars([("2026-08-26 12:00:00", 100.0), ("2026-08-26 12:00:10", 101.0)])
    result = latest_closed_10s_return_pct(
        bars, bar_end=datetime(2026, 8, 26, 12, 0, 10, tzinfo=timezone.utc)
    )
    assert result is not None
    r, close_t = result
    assert close_t == 101.0
    assert r == pytest.approx(np.log(101.0 / 100.0) * 100.0)


def test_return_pct_falls_back_to_newest_earlier_bar():
    """When the exact bar_end bar is missing, the newest bar at or before it is used."""
    bars = make_bars([("2026-08-26 12:00:00", 100.0), ("2026-08-26 12:00:10", 102.0)])
    # Ask for 12:00:30 — not present; should fall back to the 12:00:10 bar vs the 12:00:00 bar.
    result = latest_closed_10s_return_pct(
        bars, bar_end=datetime(2026, 8, 26, 12, 0, 30, tzinfo=timezone.utc)
    )
    assert result is not None
    r, close_t = result
    assert close_t == 102.0
    assert r == pytest.approx(np.log(102.0 / 100.0) * 100.0)


def test_return_pct_degenerate_inputs_return_none():
    """Empty frames, a lone bar, and non-positive closes all answer None, never raise."""
    end = datetime(2026, 8, 26, 12, 0, 10, tzinfo=timezone.utc)
    assert latest_closed_10s_return_pct(pd.DataFrame({"timestamp": [], "close": []}), bar_end=end) is None
    lone = make_bars([("2026-08-26 12:00:10", 100.0)])
    assert latest_closed_10s_return_pct(lone, bar_end=end) is None
    bad_close = make_bars([("2026-08-26 12:00:00", 0.0), ("2026-08-26 12:00:10", 100.0)])
    assert latest_closed_10s_return_pct(bad_close, bar_end=end) is None


# ---------------------------------------------------------------- fitting (smoke)


def test_fit_from_timeframe_bars_smoke():
    """Fitting on 300 seeded synthetic bars yields finite params, positive h_t, usable updates."""
    rng = np.random.default_rng(0)
    returns = rng.normal(0.0, 0.01, size=300)
    closes = 100.0 * np.exp(np.cumsum(returns))
    bars = pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=300, freq="10s", tz="UTC"),
            "close": closes,
        }
    )

    model = LiveGarch11.fit_from_timeframe_bars(bars)

    for value in (model.mu, model.omega, model.alpha, model.gamma, model.beta):
        assert np.isfinite(value)
    assert model.h_t > 0
    sigma = model.update_with_return_pct(0.5)
    assert np.isfinite(sigma) and sigma > 0


def test_fit_rejects_insufficient_data():
    """An empty frame or fewer than 20 returns is an explicit error, not a bad model."""
    empty = pd.DataFrame({"timestamp": [], "close": []})
    with pytest.raises(ValueError):
        LiveGarch11.fit_from_timeframe_bars(empty)

    tiny = pd.DataFrame(
        {
            "timestamp": pd.date_range("2026-01-01", periods=5, freq="10s", tz="UTC"),
            "close": [100.0, 101.0, 100.5, 101.5, 100.8],
        }
    )
    with pytest.raises(ValueError):
        LiveGarch11.fit_from_timeframe_bars(tiny)
