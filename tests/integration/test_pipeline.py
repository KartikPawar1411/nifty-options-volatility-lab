"""End-to-end: synthetic fixture files -> loaders -> store -> options pipeline (tmp_path only)."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from conftest import put_fixture
from fixtures import make_fixtures as fx

from nifty_vol_lab import pipeline
from nifty_vol_lab.data import loaders
from nifty_vol_lab.errors import SyntheticDataError
from nifty_vol_lab.storage import SYNTHETIC_SOURCE, assert_real_market_store

pytestmark = pytest.mark.integration
DATES = [date(2026, 3, 2), date(2026, 3, 3)]


@pytest.fixture
def loaded(settings, store, raw):
    for d in DATES:
        m = put_fixture(raw, store, fx.fo_bhavcopy(d), "nse_fo_bhavcopy", d, "fo.zip", "zip")
        loaders.load_nse_derivatives(store, settings, m, raw.read(m.relative_path))
        m = put_fixture(raw, store, fx.index_close(d), "nse_index_close", d, "ic.csv", "csv")
        loaders.load_nse_index_close(store, settings, m, raw.read(m.relative_path))
    m = put_fixture(
        raw, store, fx.ccil_money_market(DATES[1]), "ccil_money_market", DATES[1], "mm.html", "html"
    )
    loaders.load_ccil_page(store, settings, m, raw.read(m.relative_path))
    return store


def _with_curve(settings, path):
    rates = settings.rates.model_copy(update={"external_curve_path": str(path)})
    return settings.model_copy(update={"rates": rates})


def test_every_row_is_tagged_synthetic(loaded) -> None:
    assert loaded.sources_present() == {SYNTHETIC_SOURCE}
    assert set(loaded.read_panel("nse_fo_index")["source"]) == {SYNTHETIC_SOURCE}


def test_dashboard_guard_refuses_synthetic_store(loaded) -> None:
    with pytest.raises(SyntheticDataError):
        assert_real_market_store(loaded)


def test_options_pipeline_recovers_synthetic_surface(loaded, settings) -> None:
    out = pipeline.build(loaded, settings, symbols=["NIFTY"], full=True)
    daily = out["daily"]
    assert len(daily) == 2
    assert daily["cm30_atm_vol_pct"].between(15.5, 16.8).all()  # synthetic ATM vol is 16 %
    assert daily["rate_source"].str.contains("TREP").all()  # own CCIL rate, no external curve
    exp = out["expiry"]
    assert (exp["method"] == "put_call_parity").all()
    assert (exp["svi_rmse_volpts"] < 0.2).all()


def test_external_risk_free_curve_preferred_when_configured(loaded, settings, tmp_path) -> None:
    curve = pd.DataFrame(
        {
            "date": pd.to_datetime(DATES),
            "tenor_years": [0.25, 0.25],
            "zero_pct": [6.0, 6.0],
            "compounding": ["continuous"] * 2,
            "source": [SYNTHETIC_SOURCE] * 2,
        }
    )
    path = tmp_path / "risk_free_curve.parquet"
    curve.to_parquet(path)
    out = pipeline.build(loaded, _with_curve(settings, path), symbols=["NIFTY"], full=True)
    assert out["daily"]["rate_source"].str.startswith("external risk-free curve").all()
    assert (out["daily"]["rate_pct"] == 6.0).all()


def test_missing_external_curve_falls_back(loaded, settings, tmp_path) -> None:
    s2 = _with_curve(settings, tmp_path / "absent.parquet")
    out = pipeline.build(loaded, s2, symbols=["NIFTY"], full=True)
    assert out["daily"]["rate_source"].str.contains("TREP").all()
