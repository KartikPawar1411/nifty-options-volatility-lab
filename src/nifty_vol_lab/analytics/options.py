"""Index-option analytics on NSE end-of-day bhavcopy data.

Pipeline for one trade date and one underlying
----------------------------------------------
1. ``implied_forward``: for each expiry, regress C − P on K across strikes where *both* the
   call and the put traded:  C − P = DF·F − DF·K  ⇒  slope = −DF, intercept = DF·F.
   This backs the forward and the discount factor out of put-call parity, so no dividend
   yield or funding-rate assumption is needed. (C−P differences across strikes are box
   spreads; −ln(DF)/T is the box-implied financing rate.)
2. ``surface_points``: Black-76 implied vols of OTM, traded options (calls K ≥ F, puts K < F)
   priced at the published closing price, using only contracts that traded and whose
   ``SttlmPric`` equals ``ClsPric`` (otherwise the settlement is exchange-theoretical).
3. ``fit_svi``: raw-SVI fit of total variance w(k) = a + b[ρ(k−m) + √((k−m)² + σ²)].
4. ``smile_metrics``: ATM-forward vol, 25Δ risk reversal and butterfly from the fitted smile.
5. ``constant_maturity_atm`` and ``model_free_vol`` (VIX-style variance replication) give
   30-day measures comparable to India VIX.

Caveats (repeated in METHODOLOGY.md): closing prices are not synchronous across strikes, there
is no bid/ask in the bhavcopy, deep OTM quotes are a few ticks wide, and NSE index options are
European so Black-76 applies, but transaction costs (STT on exercise, spreads) are ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy.optimize import brentq, least_squares, lsq_linear
from scipy.stats import norm

from nifty_vol_lab import pricing
from nifty_vol_lab.calendars import option_time_to_expiry
from nifty_vol_lab.errors import InsufficientDataError


@dataclass(frozen=True)
class ChainFilter:
    min_premium: float = 0.5
    min_volume: int = 1
    min_days: int = 2
    pcp_band: float = 0.05  # use strikes within ±5% of spot for the parity regression
    min_pairs: int = 3


@dataclass(frozen=True)
class ExpiryForward:
    expiry: date
    T: float
    forward: float
    df: float
    rate_pct: float
    rate_source: str
    method: str
    n_pairs: int
    forward_mad: float  # median absolute deviation of the per-strike parity forwards
    box_rate_pct: float  # diagnostic only: −ln(slope)/T from the C−P on K regression
    futures_price: float | None


# ----------------------------------------------------------------------------- chain prep
def option_chain(panel: pd.DataFrame, symbol: str, trade_date: date) -> pd.DataFrame:
    """Index options for one symbol and date, with time to expiry (years, ACT/365 15:30 IST)."""
    df = panel[
        (panel["symbol"] == symbol)
        & (panel["instrument_type"] == "IDO")
        & (pd.to_datetime(panel["trade_date"]).dt.date == trade_date)
    ].copy()
    if df.empty:
        return df
    df["expiry_date"] = pd.to_datetime(df["expiry_date"]).dt.date
    df["T"] = [option_time_to_expiry(trade_date, e) for e in df["expiry_date"]]
    df["price"] = df["settlement_price"]
    # A quote is usable only if it traded AND its published settlement equals its close.
    # NSE replaces the settlement of options with no trades in the closing window by a
    # theoretical (flat-vol) price; on 26-Nov-2026 that was ~27% of *traded* index-option rows
    # and showed up as a flat ~14% IV band on the smile. Those rows are excluded.
    df["price_is_market"] = (df["settlement_price"] - df["close"]).abs() < 0.005
    df["traded"] = (df["volume_contracts"] >= 1) & df["price_is_market"]
    lot = df["lot_size"].replace(0, np.nan)
    df["oi_contracts"] = df["oi_units"] / lot
    return df


def futures_for(panel: pd.DataFrame, symbol: str, trade_date: date) -> pd.DataFrame:
    df = panel[
        (panel["symbol"] == symbol)
        & (panel["instrument_type"] == "IDF")
        & (pd.to_datetime(panel["trade_date"]).dt.date == trade_date)
    ].copy()
    df["expiry_date"] = pd.to_datetime(df["expiry_date"]).dt.date
    return df


# ----------------------------------------------------------------------------- forwards
def implied_forward(
    chain_exp: pd.DataFrame,
    spot: float,
    flt: ChainFilter,
    rate_pct: float,
    rate_source: str,
    futures_price: float | None = None,
    n_closest: int = 6,
) -> ExpiryForward | None:
    """Put-call-parity forward for one expiry, with the discount factor from an observed rate.

    DF = exp(−r·T) with r an observed INR money-market rate (``rate_source`` says which).
    For the ``n_closest`` strikes where both call and put traded and |C − P| is smallest
    (i.e. nearest the forward), F_i = K_i + (C_i − P_i)/DF; F = median(F_i).

    Why the DF is not estimated from parity: the slope of C − P on K equals −DF, but with
    non-synchronous closing prices (~10-15 index points of noise) the slope's standard error
    implies rate errors of several percent for weekly expiries. IV is almost insensitive to DF
    (100 bp of rate moves a 30-day ATM vol by < 0.02 vol points) but very sensitive to F, so F
    is taken from parity and DF from an observed rate. The regression slope is still reported
    as ``box_rate_pct`` — a data-quality diagnostic, not an input.
    """
    T = float(chain_exp["T"].iloc[0])
    expiry = chain_exp["expiry_date"].iloc[0]
    df_ = float(np.exp(-rate_pct / 100 * T))
    ok = chain_exp[chain_exp["traded"] & (chain_exp["price"] >= flt.min_premium)]
    calls = ok[ok["option_type"] == "CE"].groupby("strike")["price"].last()
    puts = ok[ok["option_type"] == "PE"].groupby("strike")["price"].last()
    both = calls.index.intersection(puts.index)
    box = float("nan")
    if len(both) >= flt.min_pairs:
        diff = calls.loc[both] - puts.loc[both]
        closest = diff.abs().sort_values().index[:n_closest]
        f_i = np.asarray(closest, dtype=float) + diff.loc[closest].to_numpy(float) / df_
        F = float(np.median(f_i))
        mad = float(np.median(np.abs(f_i - F)))
        near = [k for k in both if abs(k / spot - 1) <= flt.pcp_band]
        if len(near) >= 5:
            K = np.asarray(near, dtype=float)
            slope = np.polyfit(K, diff.loc[near].to_numpy(float), 1)[0]
            if -slope > 0:
                box = float(-np.log(-slope) / T * 100)
        if abs(F / spot - 1) < 0.15:
            return ExpiryForward(
                expiry,
                T,
                F,
                df_,
                rate_pct,
                rate_source,
                "put_call_parity",
                len(closest),
                mad,
                box,
                futures_price,
            )
    if futures_price is not None and np.isfinite(futures_price):
        return ExpiryForward(
            expiry,
            T,
            float(futures_price),
            df_,
            rate_pct,
            rate_source,
            "futures_settlement",
            len(both),
            float("nan"),
            box,
            futures_price,
        )
    return None


def forwards_for_date(
    chain: pd.DataFrame, futures: pd.DataFrame, flt: ChainFilter, rate_pct: float, rate_source: str
) -> list[ExpiryForward]:
    """Forwards for every expiry with at least ``min_days`` to expiry."""
    if chain.empty:
        return []
    spot = float(chain["underlying_price"].dropna().iloc[0])
    fut: dict[date, float] = {}
    if not futures.empty:
        traded = futures[futures["volume_contracts"] >= 1]
        fut = dict(zip(traded["expiry_date"], traded["settlement_price"], strict=True))
    out: list[ExpiryForward] = []
    for exp, g in chain.groupby("expiry_date"):
        if g["T"].iloc[0] * 365 < flt.min_days:
            continue
        f = implied_forward(g, spot, flt, rate_pct, rate_source, fut.get(exp))
        if f is not None:
            out.append(f)
    return sorted(out, key=lambda f: f.expiry)


# ----------------------------------------------------------------------------- implied vols
def surface_points(
    chain: pd.DataFrame,
    forwards: list[ExpiryForward],
    flt: ChainFilter,
    iv_bounds: tuple[float, float] = (0.01, 3.0),
) -> pd.DataFrame:
    """OTM traded quotes with implied vol, log-moneyness, forward delta and vega."""
    rows = []
    fmap = {f.expiry: f for f in forwards}
    for exp, g in chain.groupby("expiry_date"):
        f = fmap.get(exp)
        if f is None:
            continue
        otm = g[
            g["traded"]
            & (g["price"] >= flt.min_premium)
            & (
                ((g["option_type"] == "CE") & (g["strike"] >= f.forward))
                | ((g["option_type"] == "PE") & (g["strike"] < f.forward))
            )
        ]
        if otm.empty:
            continue
        cp = np.where(otm["option_type"] == "CE", 1, -1).astype(np.int32)
        K = otm["strike"].to_numpy(float)
        px = otm["price"].to_numpy(float)
        iv = np.asarray(pricing.black76_implied_vol(px, f.forward, K, f.T, f.df, cp))
        sig = np.where(np.isfinite(iv), iv, np.nan)
        d1 = (np.log(f.forward / K) + 0.5 * sig**2 * f.T) / (sig * np.sqrt(f.T))
        delta = np.where(cp > 0, norm.cdf(d1), norm.cdf(d1) - 1)  # undiscounted forward delta
        vega = np.asarray(
            pricing.black76_vega(f.forward, K, f.T, np.nan_to_num(sig, nan=0.2), f.df)
        )
        rows.append(
            pd.DataFrame(
                {
                    "expiry_date": exp,
                    "T": f.T,
                    "days": f.T * 365,
                    "strike": K,
                    "option_type": otm["option_type"].to_numpy(),
                    "price": px,
                    "forward": f.forward,
                    "df": f.df,
                    "log_moneyness": np.log(K / f.forward),
                    "iv": sig,
                    "delta_fwd": delta,
                    "vega": vega,
                    "volume_contracts": otm["volume_contracts"].to_numpy(),
                    "oi_contracts": otm["oi_contracts"].to_numpy(),
                }
            )
        )
    if not rows:
        return pd.DataFrame()
    pts = pd.concat(rows, ignore_index=True)
    pts["iv_valid"] = pts["iv"].between(*iv_bounds)
    return pts


# ----------------------------------------------------------------------------- SVI
@dataclass(frozen=True)
class SVIParams:
    a: float
    b: float
    rho: float
    m: float
    sigma: float

    def total_variance(self, k: np.ndarray | float) -> np.ndarray:
        k_ = np.asarray(k, dtype=float)
        return np.asarray(
            self.a
            + self.b * (self.rho * (k_ - self.m) + np.sqrt((k_ - self.m) ** 2 + self.sigma**2))
        )

    def vol(self, k: np.ndarray | float, T: float) -> np.ndarray:
        return np.asarray(np.sqrt(np.maximum(self.total_variance(k), 1e-12) / T))


def _svi_inner(
    k: np.ndarray, w: np.ndarray, wts: np.ndarray, m: float, sig: float
) -> tuple[np.ndarray, np.ndarray]:
    """Quasi-explicit SVI step (Zeliade 2009): for fixed (m, σ), with y = (k−m)/σ,
    w = a + d·y + c·√(y²+1) is linear in (a, d, c). Solve weighted LS, then project onto
    c ≥ 0, |d| ≤ c and a + √(c² − d²) ≥ 0 (non-negative minimum variance)."""
    y = (k - m) / sig
    z = np.sqrt(y * y + 1)
    X = np.column_stack([np.ones_like(y), y, z])
    sw = np.sqrt(wts)
    wmax = float(w.max())
    # Zeliade box: 0 <= c <= 4σ, |d| <= 4σ, |a| <= max(w); then |d| <= c by projection.
    sol = lsq_linear(
        X * sw[:, None], w * sw, bounds=([-wmax, -4 * sig, 0.0], [wmax, 4 * sig, 4 * sig])
    )
    a, d, c = (float(v) for v in sol.x)
    if abs(d) > c:
        d = float(np.clip(d, -c, c))
        a = float(np.average(w - d * y - c * z, weights=wts))
    a = max(a, -np.sqrt(max(c * c - d * d, 0.0)))
    params = np.array([a, d, c])
    return params, (X @ params - w) * sw


def fit_svi(
    k: np.ndarray,
    iv: np.ndarray,
    T: float,
    weights: np.ndarray | None = None,
    min_points: int = 5,
    max_rmse_volpts: float = 3.0,
) -> tuple[SVIParams, float]:
    """Fit raw SVI w(k) = a + b[ρ(k−m) + √((k−m)² + σ²)] to total variance w = σ_imp²·T.

    Quasi-explicit calibration: an outer bounded least-squares search over (m, σ) and an
    exact linear solve for (a, b, ρ) inside (see ``_svi_inner``). Constraints b ≥ 0, |ρ| ≤ 1
    and non-negative minimum variance are enforced. This rules out the common fit
    pathologies; full no-butterfly-arbitrage (Gatheral-Jacquier) is not guaranteed and static
    arbitrage in the quotes is reported separately. Returns (params, RMSE in vol points).
    """
    mask = np.isfinite(k) & np.isfinite(iv)
    k, iv = np.asarray(k, float)[mask], np.asarray(iv, float)[mask]
    if len(k) < min_points:
        raise InsufficientDataError(f"SVI needs {min_points} quotes, got {len(k)}")
    w_mkt = iv**2 * T
    wts = np.ones_like(k) if weights is None else np.asarray(weights, dtype=float)[mask]
    wts = wts / wts.mean()

    def resid(x: np.ndarray) -> np.ndarray:
        return _svi_inner(k, w_mkt, wts, float(x[0]), float(x[1]))[1]

    best = None
    for m0, s0 in ((float(k[np.argmin(w_mkt)]), 0.1), (0.0, 0.05), (0.0, 0.3)):
        res = least_squares(
            resid,
            np.array([np.clip(m0, -0.9, 0.9), s0]),
            bounds=([-1.0, 1e-4], [1.0, 2.0]),
            max_nfev=400,
        )
        if best is None or res.cost < best.cost:
            best = res
    assert best is not None
    m, sig = float(best.x[0]), float(best.x[1])
    (a, d, c), _ = _svi_inner(k, w_mkt, wts, m, sig)
    b = c / sig
    rho = d / c if c > 0 else 0.0
    p = SVIParams(a, b, float(np.clip(rho, -0.999, 0.999)), m, sig)
    rmse = float(np.sqrt(np.mean((p.vol(k, T) - iv) ** 2)) * 100)
    if not np.isfinite(rmse) or rmse > max_rmse_volpts:
        raise InsufficientDataError(
            f"SVI fit rejected: RMSE {rmse:.2f} vol pts > {max_rmse_volpts}"
        )
    return p, rmse


def _strike_for_delta(p: SVIParams, T: float, target_d1: float) -> float:
    def f(k: float) -> float:
        s = float(p.vol(k, T))
        return (-k + 0.5 * s * s * T) / (s * np.sqrt(T)) - target_d1

    return float(brentq(f, -2.0, 2.0))


def smile_metrics(p: SVIParams, T: float) -> dict[str, float]:
    """ATM-forward vol, 25Δ call/put vols, RR25 = σ(25Δc) − σ(25Δp), BF25 = mean − ATM (vol %).

    Deltas are undiscounted forward deltas: call 25Δ ⇔ N(d1) = 0.25, put −25Δ ⇔ N(d1) = 0.75.
    """
    atm = float(p.vol(0.0, T))
    try:
        kc = _strike_for_delta(p, T, float(norm.ppf(0.25)))
        kp = _strike_for_delta(p, T, float(norm.ppf(0.75)))
        vc, vp = float(p.vol(kc, T)), float(p.vol(kp, T))
    except ValueError:
        kc = kp = vc = vp = float("nan")
    eps = 1e-3
    skew = float((p.vol(eps, T) - p.vol(-eps, T)) / (2 * eps))
    return {
        "atm_vol_pct": atm * 100,
        "call25_vol_pct": vc * 100,
        "put25_vol_pct": vp * 100,
        "rr25_pct": (vc - vp) * 100,
        "bf25_pct": ((vc + vp) / 2 - atm) * 100,
        "k_call25": kc,
        "k_put25": kp,
        "atm_skew_dvol_dk": skew,
    }


def constant_maturity_atm(atm: pd.DataFrame, target_days: float = 30.0) -> tuple[float, str]:
    """Interpolate ATM total variance linearly in T to ``target_days``. Returns (vol %, note).

    ``atm`` needs columns T and atm_vol_pct. Outside the expiry range the nearest expiry's vol
    is used and the note says so (flat-vol extrapolation).
    """
    a = atm.dropna(subset=["atm_vol_pct"]).sort_values("T")
    if a.empty:
        return float("nan"), "no expiries"
    Tt = target_days / 365
    w = (a["atm_vol_pct"] / 100) ** 2 * a["T"]
    if Tt <= a["T"].iloc[0]:
        return float(a["atm_vol_pct"].iloc[0]), "flat extrapolation below first expiry"
    if Tt >= a["T"].iloc[-1]:
        return float(a["atm_vol_pct"].iloc[-1]), "flat extrapolation beyond last expiry"
    wt = float(np.interp(Tt, a["T"], w))
    return float(np.sqrt(wt / Tt) * 100), "interpolated in total variance"


# ----------------------------------------------------------------------------- VIX-style
def model_free_variance(
    chain_exp: pd.DataFrame, f: ExpiryForward, flt: ChainFilter
) -> tuple[float, int]:
    """CBOE / India-VIX style variance for one expiry from OTM traded option prices.

    σ² = (2/T) Σ (ΔK_i / K_i²) e^{rT} Q(K_i) − (1/T)(F/K₀ − 1)²,  e^{rT} = 1/DF,
    K₀ = first listed strike ≤ F, Q = OTM price (average of call and put at K₀).
    Differences from the official index: closing prices instead of live mid-quotes, and only
    strikes that traded (no zero-bid truncation rule). Returns (variance, strikes used).
    """
    g = chain_exp[chain_exp["traded"] & (chain_exp["price"] >= flt.min_premium)]
    calls = g[g["option_type"] == "CE"].groupby("strike")["price"].last()
    puts = g[g["option_type"] == "PE"].groupby("strike")["price"].last()
    strikes = np.array(sorted(set(calls.index) | set(puts.index)), dtype=float)
    below = strikes[strikes <= f.forward]
    if len(below) == 0:
        return float("nan"), 0
    K0 = float(below.max())
    q = {}
    for K in strikes:
        if K < K0 and K in puts.index:
            q[K] = float(puts[K])
        elif K > K0 and K in calls.index:
            q[K] = float(calls[K])
        elif K == K0:
            vals = [float(s[K]) for s in (calls, puts) if K in s.index]
            q[K] = float(np.mean(vals))
    ks = np.array(sorted(q), dtype=float)
    if len(ks) < 5:
        return float("nan"), len(ks)
    dk = np.empty_like(ks)
    dk[1:-1] = (ks[2:] - ks[:-2]) / 2
    dk[0], dk[-1] = ks[1] - ks[0], ks[-1] - ks[-2]
    qv = np.array([q[k] for k in ks])
    var = (2 / f.T) * np.sum(dk / ks**2 * qv / f.df) - (1 / f.T) * (f.forward / K0 - 1) ** 2
    return float(var), len(ks)


def vix_style_30d(variances: pd.DataFrame, target_days: float = 30.0) -> float:
    """Interpolate model-free variance between the two expiries bracketing 30 days (CBOE)."""
    v = variances.dropna(subset=["variance"]).sort_values("T")
    Tt = target_days / 365
    before = v[v["T"] <= Tt]
    after = v[v["T"] > Tt]
    if before.empty or after.empty:
        return float("nan")
    r1, r2 = before.iloc[-1], after.iloc[0]
    w1 = r1["T"] * r1["variance"] * (r2["T"] - Tt) / (r2["T"] - r1["T"])
    w2 = r2["T"] * r2["variance"] * (Tt - r1["T"]) / (r2["T"] - r1["T"])
    return float(np.sqrt((w1 + w2) / Tt) * 100)


# ----------------------------------------------------------------------------- diagnostics
def static_arbitrage_violations(chain_exp: pd.DataFrame, tol: float = 0.05) -> dict[str, int]:
    """Count monotonicity and convexity violations in traded closing prices (one expiry).

    Calls must be non-increasing and convex in K; puts non-decreasing and convex. Closing
    prices are not synchronous and carry no spread, so violations above ``tol`` (one tick) are
    data-quality signals, not executable arbitrage.
    """
    out = {"call_monotonic": 0, "call_convexity": 0, "put_monotonic": 0, "put_convexity": 0}
    g = chain_exp[chain_exp["traded"]]
    for typ, sign in (("CE", 1), ("PE", -1)):
        s = g[g["option_type"] == typ].groupby("strike")["price"].last().sort_index()
        if len(s) < 3:
            continue
        K, P = s.index.to_numpy(float), s.to_numpy(float)
        dP = np.diff(P)
        key = "call" if typ == "CE" else "put"
        out[f"{key}_monotonic"] = int((sign * dP > tol).sum())
        slopes = dP / np.diff(K)
        out[f"{key}_convexity"] = int((np.diff(slopes) * np.diff(K)[1:] < -tol).sum())
    return out


def put_call_ratios(chain: pd.DataFrame) -> pd.DataFrame:
    """PCR by expiry on open interest (contracts) and on volume (contracts)."""
    g = chain.groupby(["expiry_date", "option_type"])[["oi_contracts", "volume_contracts"]].sum()
    g = g.unstack("option_type").fillna(0)
    out = pd.DataFrame(
        {
            "call_oi": g[("oi_contracts", "CE")],
            "put_oi": g[("oi_contracts", "PE")],
            "call_volume": g[("volume_contracts", "CE")],
            "put_volume": g[("volume_contracts", "PE")],
        }
    )
    out["pcr_oi"] = out["put_oi"] / out["call_oi"].replace(0, np.nan)
    out["pcr_volume"] = out["put_volume"] / out["call_volume"].replace(0, np.nan)
    return out.reset_index()


def max_pain(chain_exp: pd.DataFrame) -> float:
    """Strike minimising total intrinsic payout to option holders (descriptive only)."""
    c = chain_exp[chain_exp["option_type"] == "CE"].groupby("strike")["oi_contracts"].sum()
    p = chain_exp[chain_exp["option_type"] == "PE"].groupby("strike")["oi_contracts"].sum()
    strikes = np.array(sorted(set(c.index) | set(p.index)), dtype=float)
    if len(strikes) == 0:
        return float("nan")
    cK, cOI = c.index.to_numpy(float), c.to_numpy(float)
    pK, pOI = p.index.to_numpy(float), p.to_numpy(float)
    pay = [
        np.sum(cOI * np.maximum(s - cK, 0)) + np.sum(pOI * np.maximum(pK - s, 0)) for s in strikes
    ]
    return float(strikes[int(np.argmin(pay))])
