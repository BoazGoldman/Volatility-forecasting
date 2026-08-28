"""Tests for src/signals/cusum.py — the CUSUM signal state machine and its volatility scaling."""

import pandas as pd

from src.signals.cusum import CusumSignal


def make_signal(k_index=0, h_index=0):
    """CusumSignal with the smallest grid values: k=0.25, h=2.0. The df is unused by update()."""
    return CusumSignal(pd.DataFrame(), k_index=k_index, h_index=h_index)


def test_positive_breach_emits_one_and_resets():
    """Repeated positive drift accumulates s_pos until it crosses h, then fires 1 and resets."""
    sig = make_signal()
    # Each +0.5 update adds 0.5 - 0.25 = 0.25 to s_pos; h=2.0 so the 9th update crosses.
    results = [sig.update(0.5) for _ in range(9)]
    assert results[:8] == [0] * 8
    assert results[8] == 1
    assert sig.s_pos == 0.0 and sig.s_neg == 0.0


def test_negative_breach_emits_minus_one_and_resets():
    """The mirrored path: negative drift fires -1 once s_neg falls below -h."""
    sig = make_signal()
    results = [sig.update(-0.5) for _ in range(9)]
    assert results[:8] == [0] * 8
    assert results[8] == -1
    assert sig.s_pos == 0.0 and sig.s_neg == 0.0


def test_small_moves_never_fire():
    """Moves inside the k allowance leave both sums at zero."""
    sig = make_signal()
    for _ in range(50):
        assert sig.update(0.1) == 0
    assert sig.s_pos == 0.0


def test_refresh_scales_k_and_h_by_volatility():
    """refresh_k_h multiplies the base k and h by the latest GARCH forecast."""
    sig = make_signal(k_index=1, h_index=1)  # base_k=0.5, base_h=3.0
    df = pd.DataFrame({"garch_forecast": [1.0, 2.0]})
    sig.refresh_k_h(df)
    assert sig.k == 1.0  # 0.5 * 2.0
    assert sig.h == 6.0  # 3.0 * 2.0


def test_refresh_clamps_h_to_bounds():
    """h is clamped to [0.01, 8.0] so a wild forecast cannot disable or hair-trigger the signal."""
    sig = make_signal()
    sig.refresh_k_h(pd.DataFrame({"garch_forecast": [100.0]}))
    assert sig.h == 8.0
    sig.refresh_k_h(pd.DataFrame({"garch_forecast": [0.0001]}))
    assert sig.h == 0.01
