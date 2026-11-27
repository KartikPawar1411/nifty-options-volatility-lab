"""Source parsers on synthetic files that reproduce each official layout."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest
from fixtures import make_fixtures as fx

from nifty_vol_lab.data import ccil, nse, rbi
from nifty_vol_lab.errors import ParseError, SchemaChangedError

D1, D0 = date(2026, 3, 3), date(2026, 3, 2)


def test_udiff_units_and_types() -> None:
    raw = nse.parse_udiff_bhavcopy(fx.fo_bhavcopy(D1))
    panel = nse.normalize_derivatives(raw, {"IDO", "IDF"})
    assert set(panel["instrument_type"]) == {"IDO", "IDF"}
    assert panel["expiry_date"].min() > D1
    assert (panel["oi_units"] % panel["lot_size"] == 0).all()


def test_udiff_schema_change_detected() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("x.csv", "TradDt,Foo\n2026-01-01,1\n")
    with pytest.raises(SchemaChangedError) as e:
        nse.parse_udiff_bhavcopy(buf.getvalue())
    assert "SttlmPric" in e.value.missing


def test_udiff_requires_single_csv() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.csv", "x")
        zf.writestr("b.csv", "y")
    with pytest.raises(ParseError):
        nse.parse_udiff_bhavcopy(buf.getvalue())


def test_index_close_parse() -> None:
    df = nse.parse_index_close(fx.index_close(D1))
    assert (df["index_date"] == D1).all()
    vix = df[df["slug"] == "INDIA_VIX"].iloc[0]
    assert vix["close"] == 15.0
    assert vix["volume"] != vix["volume"]  # '-' → NaN, not 0
    assert (
        nse.index_slug("Nifty 10 yr Benchmark G-Sec (Clean Price)")
        == "NIFTY_10_YR_BENCHMARK_G_SEC_CLEAN_PRICE"
    )


@pytest.mark.parametrize("dash", [False, True])
def test_ccil_zcyc_both_date_formats(dash: bool) -> None:
    df = ccil.parse_zcyc_page(fx.ccil_zcyc(D1, D0, dash_dates=dash))
    assert list(df["date"]) == [D1, D0]
    assert df["beta0"].iloc[0] == pytest.approx(7.01)


def test_ccil_unknown_date_format_raises() -> None:
    page = fx.ccil_zcyc(D1, D0).replace(b"2026-03-03 00:00:00.0", b"March 3rd")
    with pytest.raises(ParseError):
        ccil.parse_zcyc_page(page)


def test_ccil_tenor_yields_classification() -> None:
    df = ccil.parse_tenor_yields_page(fx.ccil_tenor(D1))
    t = df.set_index("instrument_class")
    assert t.loc["TBILL", "maturity_date"] > D1
    assert t.loc["GSEC", "coupon_pct"] == 7.0
    assert t.loc["GSEC", "maturity_date"] is None  # only the year is published
    assert t.loc["SDL", "issuer"] == "Syntheticstate"


def test_ccil_money_market() -> None:
    mm = ccil.parse_money_market_page(fx.ccil_money_market(D1))
    assert set(mm["segment"]) == {"Call", "TREP"}


def test_ccil_missing_table_is_schema_change() -> None:
    with pytest.raises(SchemaChangedError):
        ccil.parse_spot_page(b"<html><body><table><tr><th>Other</th></tr></table></body></html>")


def test_rbi_mmo_parse() -> None:
    out = rbi.parse_mmo(fx.rbi_mmo(D1))
    assert out["as_on"] == D1
    assert out["segments"]["CALL"]["wavg_pct"] == 5.55
    assert out["segments"]["TREPS"]["volume_inr_cr"] == 400000.0
    assert out["sdf_rate_pct"] == 5.25 and out["msf_rate_pct"] == 5.75
    assert out["net_liquidity_total_inr_cr"] == -50000.0
    assert out["net_durable_liquidity"] == (300000.0, date(2026, 3, 1))


def test_rbi_policy_rates() -> None:
    r = rbi.parse_homepage_policy_rates(fx.rbi_home())
    assert r == {"REPO": 5.5, "SDF": 5.25, "MSF": 5.75, "BANK_RATE": 5.75}


def test_rbi_rss() -> None:
    xml = (
        b"<?xml version='1.0'?><rss><channel><item><title>Money Market Operations as on "
        b"March 3, 2026</title><link>https://example.invalid/x</link>"
        b"<pubDate>Wed, 04 Mar 2026 09:00:00</pubDate></item></channel></rss>"
    )
    items = rbi.mmo_items(rbi.parse_rss(xml))
    assert items[0][0] == D1
    assert items[0][1].published_at is not None and items[0][1].published_at.tzinfo is not None
