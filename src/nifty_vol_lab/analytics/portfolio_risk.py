"""Risk of a portfolio of index options and futures, priced with the C++ Black-76 kernels.

Market state for a trade date comes from the pipeline's ``expiry`` table: forward F, discount
factor, time T and the fitted SVI smile of each expiry (vol at the position's strike).

* **Greeks** (per position and total), converted to rupees with the lot size:
  delta ₹ per 1 % move of the forward = Δ · F · 1 % · units; gamma ₹ per (1 % move)² ;
  vega ₹ per vol point; theta ₹ per calendar day.
* **Scenario grid**: full revaluation for forward shocks × parallel vol shifts (vol points),
  sticky-strike (each strike keeps its own smile vol plus the shift). Futures move 1:1.
* **Historical simulation**: each historical session's joint move (log return of the index,
  change in 30-day ATM implied vol) is applied to today's portfolio, one day of time decay
  included, giving a P&L distribution; VaR and expected shortfall at 95 % / 99 %.

Limitations: smiles shift in parallel (no skew dynamics), one underlying per position set,
the historical window is the loaded sample (~140 sessions), and positions are re-priced at
model (mid) values, ignoring bid-ask and liquidity at exit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from nifty_vol_lab import pricing
from nifty_vol_lab.analytics.options import SVIParams
from nifty_vol_lab.errors import InsufficientDataError


@dataclass(frozen=True)
class Position:
    expiry: date
    kind: str  # "CE" | "PE" | "FUT"
    strike: float
    lots: float  # signed: + long, − short


def market_state(expiry_table: pd.DataFrame, symbol: str, trade_date: date) -> pd.DataFrame:
    s = expiry_table[
        (expiry_table["symbol"] == symbol) & (expiry_table["trade_date"] == trade_date)
    ]
    if s.empty:
        raise InsufficientDataError(f"no market state for {symbol} on {trade_date}")
    return s.set_index("expiry_date")


def _vol(row: pd.Series, K: float) -> float:
    if pd.isna(row.get("svi_a")):
        return float(row["atm_vol_pct"]) / 100 if pd.notna(row.get("atm_vol_pct")) else np.nan
    p = SVIParams(row["svi_a"], row["svi_b"], row["svi_rho"], row["svi_m"], row["svi_sigma"])
    return float(p.vol(np.log(K / row["forward"]), row["T"]))


def _value(
    pos: Position, row: pd.Series, f_shift: float = 0.0, v_shift: float = 0.0, dt: float = 0.0
) -> float:
    F = float(row["forward"]) * (1 + f_shift)
    if pos.kind == "FUT":
        return F
    T = max(float(row["T"]) - dt, 1e-6)
    sig = max(_vol(row, pos.strike) + v_shift, 1e-4)
    cp = 1 if pos.kind == "CE" else -1
    return float(np.asarray(pricing.black76_price(F, pos.strike, T, sig, float(row["df"]), cp)))


def greeks(positions: list[Position], state: pd.DataFrame, lot_size: float) -> pd.DataFrame:
    rows = []
    for p in positions:
        if p.expiry not in state.index:
            raise InsufficientDataError(f"expiry {p.expiry} not listed on this date")
        r = state.loc[p.expiry]
        units = p.lots * lot_size
        F, T, df_ = float(r["forward"]), float(r["T"]), float(r["df"])
        if p.kind == "FUT":
            d, g, v, th, sig = 1.0, 0.0, 0.0, 0.0, np.nan
            px = F
        else:
            cp = 1 if p.kind == "CE" else -1
            sig = _vol(r, p.strike)
            px = float(np.asarray(pricing.black76_price(F, p.strike, T, sig, df_, cp)))
            d = float(np.asarray(pricing.black76_delta(F, p.strike, T, sig, df_, cp)))
            g = float(np.asarray(pricing.black76_gamma(F, p.strike, T, sig, df_)))
            v = float(np.asarray(pricing.black76_vega(F, p.strike, T, sig, df_)))
            th = float(np.asarray(pricing.black76_theta(F, p.strike, T, sig, df_, cp)))
        rows.append(
            {
                "expiry": p.expiry,
                "kind": p.kind,
                "strike": p.strike,
                "lots": p.lots,
                "vol_pct": sig * 100,
                "price_pts": px,
                "value_inr": px * units,
                "delta_inr_per_1pct": d * F * 0.01 * units,
                "gamma_inr_per_1pct2": 0.5 * g * (F * 0.01) ** 2 * units,
                "vega_inr_per_volpt": v / 100 * units,
                "theta_inr_per_day": th / 365 * units,
            }
        )
    out = pd.DataFrame(rows)
    tot = out[
        [
            "value_inr",
            "delta_inr_per_1pct",
            "gamma_inr_per_1pct2",
            "vega_inr_per_volpt",
            "theta_inr_per_day",
        ]
    ].sum()
    return pd.concat([out, pd.DataFrame([{"kind": "TOTAL", **tot.to_dict()}])], ignore_index=True)


def portfolio_value(
    positions: list[Position],
    state: pd.DataFrame,
    lot_size: float,
    f_shift: float = 0.0,
    v_shift: float = 0.0,
    dt: float = 0.0,
) -> float:
    return float(
        sum(
            _value(p, state.loc[p.expiry], f_shift, v_shift, dt) * p.lots * lot_size
            for p in positions
        )
    )


def scenario_grid(
    positions: list[Position],
    state: pd.DataFrame,
    lot_size: float,
    spot_shocks: tuple[float, ...] = (-0.10, -0.05, -0.02, 0.0, 0.02, 0.05, 0.10),
    vol_shifts_pts: tuple[float, ...] = (-5, -2, 0, 2, 5),
) -> pd.DataFrame:
    """P&L (₹) vs today for forward shocks (rows, %) × parallel vol shifts (columns, vol pts)."""
    base = portfolio_value(positions, state, lot_size)
    grid = {}
    for dv in vol_shifts_pts:
        grid[f"{dv:+g} vol"] = [
            portfolio_value(positions, state, lot_size, s, dv / 100) - base for s in spot_shocks
        ]
    return pd.DataFrame(grid, index=[f"{s * 100:+g}%" for s in spot_shocks])


def historical_var(
    positions: list[Position],
    state: pd.DataFrame,
    lot_size: float,
    history: pd.DataFrame,
    min_obs: int = 60,
) -> dict[str, object]:
    """Historical simulation over joint (index log return, ATM IV change) daily moves.

    ``history`` needs columns ``ret`` (decimal log return) and ``d_iv`` (decimal vol change).
    """
    h = history.dropna(subset=["ret", "d_iv"])
    if len(h) < min_obs:
        raise InsufficientDataError(
            f"historical VaR needs {min_obs} joint observations, have {len(h)}"
        )
    base = portfolio_value(positions, state, lot_size)
    pnl = np.array(
        [
            portfolio_value(positions, state, lot_size, float(np.expm1(r)), float(v), dt=1 / 365)
            - base
            for r, v in zip(h["ret"], h["d_iv"], strict=True)
        ]
    )
    out: dict[str, object] = {"n_obs": len(pnl), "pnl": pnl}
    for q in (0.95, 0.99):
        var = -float(np.quantile(pnl, 1 - q))
        tail = pnl[pnl <= -var]
        out[f"var_{int(q * 100)}_inr"] = var
        out[f"es_{int(q * 100)}_inr"] = -float(tail.mean()) if len(tail) else var
    return out
