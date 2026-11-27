"""C++ kernels vs the independent NumPy/SciPy reference, plus textbook and no-arbitrage checks."""

from __future__ import annotations

import numpy as np
import pytest

from nifty_vol_lab import pricing
from nifty_vol_lab.pricing import reference as ref

rng = np.random.default_rng(7)
N = 400
F = rng.uniform(50, 30000, N)
K = F * np.exp(rng.uniform(-0.4, 0.4, N))
T = rng.uniform(2 / 365, 3.0, N)
SIG = rng.uniform(0.05, 0.9, N)
DF = np.exp(-rng.uniform(0.0, 0.12, N) * T)
CP = rng.choice([1, -1], N).astype(np.int32)


def test_backend_is_compiled() -> None:
    assert pricing.BACKEND == "cpp", "C++ extension not built; run `uv sync`"


@pytest.mark.parametrize("name", ["black76_price", "black76_delta", "black76_theta"])
def test_cpp_matches_reference_with_type(name: str) -> None:
    a = np.asarray(getattr(pricing, name)(F, K, T, SIG, DF, CP))
    b = np.asarray(getattr(ref, name)(F, K, T, SIG, DF, CP))
    np.testing.assert_allclose(a, b, rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize(
    "name", ["black76_gamma", "black76_vega", "black76_vanna", "black76_volga"]
)
def test_cpp_matches_reference_no_type(name: str) -> None:
    a = np.asarray(getattr(pricing, name)(F, K, T, SIG, DF))
    b = np.asarray(getattr(ref, name)(F, K, T, SIG, DF))
    np.testing.assert_allclose(a, b, rtol=1e-8, atol=1e-10)


def test_hull_textbook_values() -> None:
    # Hull, Example 15.6: S=42, K=40, r=10%, σ=20%, T=0.5
    assert float(pricing.bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, 1)) == pytest.approx(
        4.7594, abs=5e-4
    )
    assert float(pricing.bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, -1)) == pytest.approx(
        0.8086, abs=5e-4
    )


def test_put_call_parity() -> None:
    c = np.asarray(pricing.black76_price(F, K, T, SIG, DF, 1))
    p = np.asarray(pricing.black76_price(F, K, T, SIG, DF, -1))
    np.testing.assert_allclose(c - p, DF * (F - K), rtol=1e-10, atol=1e-8)


def test_implied_vol_round_trip_and_agreement() -> None:
    px = np.asarray(pricing.black76_price(F, K, T, SIG, DF, CP))
    intrinsic = np.where(CP > 0, DF * np.maximum(F - K, 0), DF * np.maximum(K - F, 0))
    ok = (px - intrinsic) > 1e-7 * F
    iv_c = np.asarray(pricing.black76_implied_vol(px, F, K, T, DF, CP))
    iv_r = ref.black76_implied_vol(px, F, K, T, DF, CP)
    np.testing.assert_allclose(iv_c[ok], SIG[ok], atol=1e-6)
    np.testing.assert_allclose(iv_c[ok], iv_r[ok], atol=1e-6)


def test_implied_vol_outside_bounds_is_nan() -> None:
    f, k, t, d = 100.0, 90.0, 0.25, 0.985
    assert np.isnan(pricing.black76_implied_vol(d * 10 - 0.01, f, k, t, d, 1))  # < intrinsic
    assert np.isnan(pricing.black76_implied_vol(d * f, f, k, t, d, 1))  # ≥ upper bound
    assert np.isnan(pricing.black76_implied_vol(-1.0, f, k, t, d, 1))
    assert np.isnan(pricing.black76_price(f, k, -1.0, 0.2, d, 1))


def test_broadcasting_scalar_and_array() -> None:
    out = np.asarray(pricing.black76_price(100.0, np.array([90.0, 100.0, 110.0]), 1.0, 0.2, 1.0, 1))
    assert out.shape == (3,)
    assert out[0] > out[1] > out[2]


def test_greeks_signs() -> None:
    assert float(pricing.black76_delta(100, 100, 1, 0.2, 1, 1)) > 0
    assert float(pricing.black76_delta(100, 100, 1, 0.2, 1, -1)) < 0
    assert float(pricing.black76_gamma(100, 100, 1, 0.2, 1)) > 0
    assert float(pricing.black76_vega(100, 100, 1, 0.2, 1)) > 0
