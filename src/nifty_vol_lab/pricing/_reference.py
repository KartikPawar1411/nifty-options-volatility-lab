"""Pure NumPy/SciPy reference implementation of the pricing kernels.

It exists for two reasons:

1. Independent cross-check of the C++ core in the test-suite (two implementations written
   separately must agree to ~1e-10).
2. A documented fallback when the compiled extension is unavailable (e.g. a machine without a
   C++ toolchain). The active backend is always reported via ``pricing.BACKEND`` and shown in
   the dashboards; the fallback is never used silently.

All functions broadcast over NumPy arrays. ``is_call`` is +1 for calls and -1 for puts.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy.optimize import brentq
from scipy.stats import norm

FloatArray = NDArray[np.float64]


def _arr(*xs: ArrayLike) -> list[FloatArray]:
    return [np.asarray(x, dtype=np.float64) for x in xs]


def norm_cdf(x: ArrayLike) -> FloatArray:
    return np.asarray(norm.cdf(np.asarray(x, dtype=np.float64)), dtype=np.float64)


def norm_pdf(x: ArrayLike) -> FloatArray:
    return np.asarray(norm.pdf(np.asarray(x, dtype=np.float64)), dtype=np.float64)


def _d12(
    F: FloatArray, K: FloatArray, T: FloatArray, sigma: FloatArray
) -> tuple[FloatArray, FloatArray]:
    with np.errstate(divide="ignore", invalid="ignore"):
        st = sigma * np.sqrt(T)
        d1 = (np.log(F / K) + 0.5 * sigma**2 * T) / st
    return d1, d1 - st


def _valid(F: FloatArray, K: FloatArray, T: FloatArray, df: FloatArray) -> NDArray[np.bool_]:
    return np.asarray((F > 0) & (K > 0) & (T > 0) & (df > 0), dtype=bool)


def black76_price(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike, is_call: ArrayLike
) -> FloatArray:
    """C = df[F N(d1) - K N(d2)],  P = df[K N(-d2) - F N(-d1)]."""
    F_, K_, T_, s_, df_, cp = _arr(F, K, T, sigma, df, is_call)
    d1, d2 = _d12(F_, K_, T_, s_)
    call = df_ * (F_ * norm.cdf(d1) - K_ * norm.cdf(d2))
    put = df_ * (K_ * norm.cdf(-d2) - F_ * norm.cdf(-d1))
    out = np.where(cp > 0, call, put)
    zero_vol = np.where(cp > 0, df_ * np.maximum(F_ - K_, 0), df_ * np.maximum(K_ - F_, 0))
    out = np.where(s_ == 0, zero_vol, out)
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ >= 0), out, np.nan), dtype=np.float64)


def black76_delta(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike, is_call: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_, cp = _arr(F, K, T, sigma, df, is_call)
    d1, _ = _d12(F_, K_, T_, s_)
    out = np.where(cp > 0, df_ * norm.cdf(d1), -df_ * norm.cdf(-d1))
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_gamma(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_ = _arr(F, K, T, sigma, df)
    d1, _ = _d12(F_, K_, T_, s_)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = df_ * norm.pdf(d1) / (F_ * s_ * np.sqrt(T_))
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_vega(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_ = _arr(F, K, T, sigma, df)
    d1, _ = _d12(F_, K_, T_, s_)
    out = df_ * F_ * norm.pdf(d1) * np.sqrt(T_)
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_theta(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike, is_call: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_, cp = _arr(F, K, T, sigma, df, is_call)
    d1, _ = _d12(F_, K_, T_, s_)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = -np.log(df_) / T_
        out = r * black76_price(F_, K_, T_, s_, df_, cp) - df_ * F_ * norm.pdf(d1) * s_ / (
            2 * np.sqrt(T_)
        )
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_vanna(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_ = _arr(F, K, T, sigma, df)
    d1, d2 = _d12(F_, K_, T_, s_)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = -df_ * norm.pdf(d1) * d2 / s_
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_volga(
    F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, df: ArrayLike
) -> FloatArray:
    F_, K_, T_, s_, df_ = _arr(F, K, T, sigma, df)
    d1, d2 = _d12(F_, K_, T_, s_)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = black76_vega(F_, K_, T_, s_, df_) * d1 * d2 / s_
    return np.asarray(np.where(_valid(F_, K_, T_, df_) & (s_ > 0), out, np.nan), dtype=np.float64)


def black76_implied_vol(
    price: ArrayLike, F: ArrayLike, K: ArrayLike, T: ArrayLike, df: ArrayLike, is_call: ArrayLike
) -> FloatArray:
    """Brent root-find of Black-76 price - market price on [1e-6, 10]. NaN if no solution."""
    p_, F_, K_, T_, df_, cp = np.broadcast_arrays(*_arr(price, F, K, T, df, is_call))
    out = np.full(p_.shape, np.nan)
    for idx in np.ndindex(p_.shape):
        p, f, k, t, d, c = (float(a[idx]) for a in (p_, F_, K_, T_, df_, cp))
        if not (f > 0 and k > 0 and t > 0 and d > 0 and p > 0 and np.isfinite(p)):
            continue
        intrinsic = d * max(f - k, 0.0) if c > 0 else d * max(k - f, 0.0)
        upper = d * f if c > 0 else d * k
        if p < intrinsic - 1e-12 or p >= upper or p - intrinsic < 1e-14:
            continue

        def objective(
            s: float,
            p: float = p,
            f: float = f,
            k: float = k,
            t: float = t,
            d: float = d,
            c: float = c,
        ) -> float:
            return float(black76_price(f, k, t, s, d, c)) - p

        if objective(10.0) < 0:
            continue
        out[idx] = brentq(objective, 1e-6, 10.0, xtol=1e-14, rtol=1e-12, maxiter=200)
    return out


def bs_price(
    S: ArrayLike,
    K: ArrayLike,
    T: ArrayLike,
    r: ArrayLike,
    q: ArrayLike,
    sigma: ArrayLike,
    is_call: ArrayLike,
) -> FloatArray:
    S_, K_, T_, r_, q_, s_, cp = _arr(S, K, T, r, q, sigma, is_call)
    F = S_ * np.exp((r_ - q_) * T_)
    return black76_price(F, K_, T_, s_, np.exp(-r_ * T_), cp)
