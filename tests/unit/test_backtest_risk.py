"""Delta-hedged backtest and portfolio risk on a synthetic Black-76 world (fixtures only)."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fixtures import make_fixtures as fx

from nifty_vol_lab import pipeline
from nifty_vol_lab.analytics import options as O
from nifty_vol_lab.analytics.backtest import CostAssumptions, run_backtest, run_cycle
from nifty_vol_lab.analytics.portfolio_risk import (
    Position,
    greeks,
    historical_var,
    market_state,
    portfolio_value,
    scenario_grid,
)
from nifty_vol_lab.data import nse
from nifty_vol_lab.errors import InsufficientDataError

EXPIRY = date(2026, 3, 31)
NEXT = date(2026, 4, 28)


def _world(spots: list[float]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Synthetic sessions (weekdays from 2-Mar) with fixed expiries and a given spot path."""
    days, d = [], date(2026, 3, 2)
    while len(days) < len(spots):
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    days[-1] = EXPIRY  # last session is the expiry day
    frames = []
    for td, s in zip(days, spots, strict=True):
        exps = tuple(x for x in ((EXPIRY - td).days, (NEXT - td).days) if x >= 0)
        raw = nse.parse_udiff_bhavcopy(fx.fo_bhavcopy(td, exps, spot=s))
        frames.append(nse.normalize_derivatives(raw, {"IDO", "IDF"}))
    panel = pd.concat(frames, ignore_index=True)
    flt = O.ChainFilter(min_premium=0.05, min_days=0)
    exp_rows = []
    for td, day in panel.groupby("trade_date"):
        if td == EXPIRY:
            continue
        _, e, _ = pipeline.analyse_date(day, "NIFTY", td, flt, fx.RATE * 100, "test", (0.01, 3))
        exp_rows.append(e)
    expiry = pd.concat(exp_rows, ignore_index=True)
    return panel, expiry


def _path(vol: float, n: int = 15, s0: float = 20000.0) -> list[float]:
    """Alternating +/- moves whose realised variance equals ``vol`` (calendar-time scaled)."""
    days, d = [], date(2026, 3, 2)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    days[-1] = EXPIRY
    out = [s0]
    for i in range(1, n):
        dt = (days[i] - days[i - 1]).days / 365
        out.append(out[-1] * float(np.exp((1 if i % 2 else -1) * vol * np.sqrt(dt))))
    return out


@pytest.mark.parametrize(("vol", "sign"), [(0.0, 1), (0.45, -1)])
def test_hedged_short_straddle_sign_follows_realised_vs_implied(vol: float, sign: int) -> None:
    panel, expiry = _world(_path(vol))
    daily, summ = run_cycle(
        panel, expiry, "NIFTY", EXPIRY, date(2026, 3, 2), side=-1, costs=CostAssumptions(0, 0, 0)
    )
    assert summ["model_marked_days"] == 0
    assert np.sign(summ["net_pnl_inr"]) == sign  # earns theta if RV << IV, loses if RV >> IV
    last = daily.iloc[-1]  # expiry: options settle at intrinsic against the index close
    assert last["call"] == pytest.approx(max(last["underlying"] - last["strike"], 0))
    assert last["hedge_units"] == 0


def test_hedged_pnl_small_when_realised_equals_implied() -> None:
    panel, expiry = _world(_path(fx.smile_vol(0.0)))
    _, summ = run_cycle(
        panel, expiry, "NIFTY", EXPIRY, date(2026, 3, 2), side=-1, costs=CostAssumptions(0, 0, 0)
    )
    premium_inr = summ["entry_premium_pts"] * summ["lot_size"]
    assert abs(summ["net_pnl_inr"]) < 0.25 * premium_inr
    assert abs(summ["hedge_pnl_inr"]) > 0


def test_costs_reduce_pnl() -> None:
    panel, expiry = _world([20000, 20100, 20050, 20200, 20150, 20300, 20250, 20100])
    _, free = run_cycle(
        panel, expiry, "NIFTY", EXPIRY, date(2026, 3, 2), costs=CostAssumptions(0, 0, 0)
    )
    _, costly = run_cycle(panel, expiry, "NIFTY", EXPIRY, date(2026, 3, 2))
    assert costly["cost_inr"] > 0
    assert costly["net_pnl_inr"] == pytest.approx(free["net_pnl_inr"] - costly["cost_inr"])


def test_incomplete_cycle_reported() -> None:
    panel, expiry = _world([20000, 20100, 20050])
    panel = panel[panel["trade_date"] < EXPIRY]
    with pytest.raises(InsufficientDataError):
        run_backtest(panel, expiry, "NIFTY")


def test_greeks_match_revaluation() -> None:
    _panel, expiry = _world([20000, 20100, 20050])
    st = market_state(expiry, "NIFTY", date(2026, 3, 2))
    k = 20000.0
    pos = [Position(EXPIRY, "CE", k, -1), Position(EXPIRY, "PE", k, -1)]
    g = greeks(pos, st, 50).set_index("kind")
    h = 1e-4
    up = portfolio_value(pos, st, 50, f_shift=h)
    dn = portfolio_value(pos, st, 50, f_shift=-h)
    fwd = float(st.loc[EXPIRY, "forward"])
    fd_delta_per_1pct = (up - dn) / (2 * h * fwd) * fwd * 0.01
    assert g.loc["TOTAL", "delta_inr_per_1pct"] == pytest.approx(
        fd_delta_per_1pct, rel=1e-3, abs=1.0
    )
    assert g.loc["TOTAL", "vega_inr_per_volpt"] < 0  # short straddle is short vega
    assert g.loc["TOTAL", "theta_inr_per_day"] > 0  # and earns time decay


def test_scenario_grid_centre_is_zero() -> None:
    _panel, expiry = _world([20000, 20100, 20050])
    st = market_state(expiry, "NIFTY", date(2026, 3, 2))
    grid = scenario_grid([Position(EXPIRY, "CE", 20000.0, -1)], st, 50)
    assert grid.loc["+0%", "+0 vol"] == pytest.approx(0.0, abs=1e-6)
    assert grid.loc["+10%", "+0 vol"] < 0  # short call loses in a rally


def test_historical_var_needs_sample() -> None:
    _panel, expiry = _world([20000, 20100, 20050])
    st = market_state(expiry, "NIFTY", date(2026, 3, 2))
    pos = [Position(EXPIRY, "CE", 20000.0, -1)]
    with pytest.raises(InsufficientDataError):
        historical_var(pos, st, 50, pd.DataFrame({"ret": [0.01], "d_iv": [0.0]}))
    rng = np.random.default_rng(0)
    hist = pd.DataFrame({"ret": rng.normal(0, 0.01, 200), "d_iv": rng.normal(0, 0.005, 200)})
    v = historical_var(pos, st, 50, hist)
    assert v["var_99_inr"] >= v["var_95_inr"] > 0
    assert v["es_99_inr"] >= v["var_99_inr"]
