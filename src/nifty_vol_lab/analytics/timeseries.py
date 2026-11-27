"""Time-series statistics used across projects. Pure functions on pandas objects.

Annualisation: volatilities are annualised with the *observed* number of trading days per
year in the sample (``trading_days_per_year``), not an assumed 252, unless a caller passes a
factor explicitly. NSE trades ~245-250 days a year.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def trading_days_per_year(index: pd.DatetimeIndex) -> float:
    """Observed trading days per calendar year in a date index (falls back to 252)."""
    if len(index) < 40:
        return 252.0
    span_years = (index.max() - index.min()).days / 365.25
    return float((len(index) - 1) / span_years) if span_years > 0 else 252.0


def log_returns(prices: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    """ln(P_t / P_{t-1}). Gaps in the input stay gaps (no fill)."""
    return np.log(prices / prices.shift(1))


def rolling_vol(returns: pd.Series, window: int, annualisation: float | None = None) -> pd.Series:
    """Rolling close-to-close volatility in % p.a.: sqrt(ann) · std(r, window) · 100."""
    ann = annualisation or trading_days_per_year(pd.DatetimeIndex(returns.index))
    return returns.rolling(window, min_periods=window).std(ddof=1) * np.sqrt(ann) * 100


def parkinson_vol(
    high: pd.Series, low: pd.Series, window: int, annualisation: float | None = None
) -> pd.Series:
    """Parkinson (1980) range estimator, % p.a.: σ² = mean(ln(H/L)²) / (4 ln 2).

    More efficient than close-to-close for a driftless diffusion; biased low when trading is
    discontinuous (overnight gaps are ignored).
    """
    ann = annualisation or trading_days_per_year(pd.DatetimeIndex(high.index))
    hl = np.log(high / low) ** 2
    var = hl.rolling(window, min_periods=window).mean() / (4 * np.log(2))
    return np.sqrt(var * ann) * 100


def garman_klass_vol(
    open_: pd.Series,
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    window: int,
    annualisation: float | None = None,
) -> pd.Series:
    """Garman-Klass (1980) OHLC estimator, % p.a.:
    σ² = mean(0.5 ln(H/L)² − (2 ln 2 − 1) ln(C/O)²).  Ignores overnight jumps.
    """
    ann = annualisation or trading_days_per_year(pd.DatetimeIndex(close.index))
    term = 0.5 * np.log(high / low) ** 2 - (2 * np.log(2) - 1) * np.log(close / open_) ** 2
    var = term.rolling(window, min_periods=window).mean()
    return np.sqrt(var.clip(lower=0) * ann) * 100


def drawdown(levels: pd.Series) -> pd.Series:
    """Percentage drawdown from the running peak (≤ 0)."""
    peak = levels.cummax()
    return (levels / peak - 1) * 100


def period_return(levels: pd.Series, periods: int) -> float:
    s = levels.dropna()
    if len(s) <= periods:
        return float("nan")
    return float((s.iloc[-1] / s.iloc[-1 - periods] - 1) * 100)


def rolling_corr(a: pd.Series, b: pd.Series, window: int) -> pd.Series:
    df = pd.concat([a, b], axis=1, sort=True).dropna()
    return df.iloc[:, 0].rolling(window, min_periods=window).corr(df.iloc[:, 1])


def change_bp(series_pct: pd.Series, periods: int = 1) -> pd.Series:
    """Change in basis points of a series quoted in percent."""
    return (series_pct - series_pct.shift(periods)) * 100


def percentile_rank(series: pd.Series, value: float) -> float:
    """Share (%) of observations ≤ value — 'where does today sit in its history'."""
    s = series.dropna()
    return float((s <= value).mean() * 100) if len(s) else float("nan")
