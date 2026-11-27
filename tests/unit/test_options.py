"""Options analytics recover known parameters from a synthetic Black-76 chain."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest
from fixtures import make_fixtures as fx

from nifty_vol_lab.analytics import options as O
from nifty_vol_lab.data import nse

TD = date(2026, 3, 2)
FLT = O.ChainFilter(min_premium=0.05)


@pytest.fixture(scope="module")
def chain_and_fwds() -> tuple[pd.DataFrame, list[O.ExpiryForward]]:
    panel = nse.normalize_derivatives(nse.parse_udiff_bhavcopy(fx.fo_bhavcopy(TD)), {"IDO", "IDF"})
    chain = O.option_chain(panel, "NIFTY", TD)
    fut = O.futures_for(panel, "NIFTY", TD)
    fwds = O.forwards_for_date(chain, fut, FLT, rate_pct=fx.RATE * 100, rate_source="test")
    return chain, fwds


def test_parity_forward_recovered(chain_and_fwds) -> None:
    _chain, fwds = chain_and_fwds
    assert len(fwds) == 3
    for f in fwds:
        # fixtures price with T = days/365 from the trade date; option_time_to_expiry uses the
        # same 15:30→15:30 convention, so the forward must match spot·e^{carry·T}
        expected = fx.SPOT * math.exp(fx.CARRY * f.T)
        assert f.forward == pytest.approx(expected, rel=2e-5)
        assert f.method == "put_call_parity"
        assert f.df == pytest.approx(math.exp(-fx.RATE * f.T))


def test_implied_vols_recover_smile(chain_and_fwds) -> None:
    chain, fwds = chain_and_fwds
    pts = O.surface_points(chain, fwds, FLT)
    assert pts["iv_valid"].all()
    expected = np.array([fx.smile_vol(k) for k in pts["log_moneyness"]])
    # fixture prices are rounded to 4 dp → tiny IV error, larger for low-vega wings
    np.testing.assert_allclose(pts["iv"], expected, atol=2e-4)
    assert set(pts["option_type"]) == {"CE", "PE"}
    calls = pts[pts["option_type"] == "CE"]
    assert (calls["strike"] >= calls["forward"]).all()


def test_untraded_quotes_excluded(chain_and_fwds) -> None:
    chain, fwds = chain_and_fwds
    pts = O.surface_points(chain, fwds, FLT)
    assert pts["strike"].max() < fx.SPOT * 1.2  # the untraded 1.5x strike never enters


def test_svi_fit_and_smile_metrics(chain_and_fwds) -> None:
    chain, fwds = chain_and_fwds
    pts = O.surface_points(chain, fwds, FLT)
    g = pts[pts["expiry_date"] == fwds[1].expiry]
    p, rmse = O.fit_svi(g["log_moneyness"].to_numpy(), g["iv"].to_numpy(), fwds[1].T)
    assert rmse < 0.15  # vol points
    m = O.smile_metrics(p, fwds[1].T)
    assert m["atm_vol_pct"] == pytest.approx(fx.smile_vol(0) * 100, abs=0.1)
    assert m["rr25_pct"] < 0  # synthetic smile has negative slope in k: puts richer


def test_flat_smile_has_zero_rr_bf() -> None:
    p = O.SVIParams(a=0.04 * 0.1, b=0.0, rho=0.0, m=0.0, sigma=0.1)  # w = const → flat vol
    m = O.smile_metrics(p, 0.1)
    assert m["rr25_pct"] == pytest.approx(0.0, abs=1e-9)
    assert m["bf25_pct"] == pytest.approx(0.0, abs=1e-9)
    assert m["atm_vol_pct"] == pytest.approx(20.0)


def test_model_free_variance_close_to_atm_variance(chain_and_fwds) -> None:
    chain, fwds = chain_and_fwds
    f = fwds[1]
    g = chain[chain["expiry_date"] == f.expiry]
    var, n = O.model_free_variance(g, f, FLT)
    assert n > 20
    # smile is convex, so model-free variance exceeds ATM variance, but by a bounded amount
    assert fx.smile_vol(0) ** 2 < var < 0.20**2


def test_no_static_arbitrage_in_model_prices(chain_and_fwds) -> None:
    chain, fwds = chain_and_fwds
    g = chain[chain["expiry_date"] == fwds[1].expiry]
    assert all(v == 0 for v in O.static_arbitrage_violations(g, tol=1e-3).values())


def test_constant_maturity_interpolates_total_variance() -> None:
    atm = pd.DataFrame({"T": [20 / 365, 40 / 365], "atm_vol_pct": [10.0, 20.0]})
    v, note = O.constant_maturity_atm(atm, 30)
    w = (0.1**2 * 20 / 365 + 0.2**2 * 40 / 365) / 2
    assert v == pytest.approx(math.sqrt(w / (30 / 365)) * 100)
    assert "interpolated" in note
    assert O.constant_maturity_atm(atm, 5)[1].startswith("flat")


def test_max_pain_simple() -> None:
    ch = pd.DataFrame(
        {
            "option_type": ["CE", "CE", "PE", "PE"],
            "strike": [100, 110, 90, 100],
            "oi_contracts": [10, 10, 10, 10],
        }
    )
    assert O.max_pain(ch) == 100


def test_pcr() -> None:
    ch = pd.DataFrame(
        {
            "expiry_date": [TD] * 2,
            "option_type": ["CE", "PE"],
            "oi_contracts": [100.0, 150.0],
            "volume_contracts": [10, 5],
        }
    )
    r = O.put_call_ratios(ch).iloc[0]
    assert r["pcr_oi"] == pytest.approx(1.5)
    assert r["pcr_volume"] == pytest.approx(0.5)


def test_theoretical_settlement_excluded() -> None:
    # regression: traded options whose SttlmPric != ClsPric carry exchange-theoretical prices
    panel = nse.normalize_derivatives(nse.parse_udiff_bhavcopy(fx.fo_bhavcopy(TD)), {"IDO", "IDF"})
    i = panel.index[(panel["instrument_type"] == "IDO")][10]
    panel.loc[i, "settlement_price"] = panel.loc[i, "close"] * 0.5
    chain = O.option_chain(panel, "NIFTY", TD)
    assert not chain.loc[i, "traded"]
    assert chain["traded"].sum() == (chain["volume_contracts"] >= 1).sum() - 1
