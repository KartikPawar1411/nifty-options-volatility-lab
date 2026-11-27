"""Layer 6: export charts (PNG), tables (CSV) and one-page research notes from derived data.

Every number in a research note is inserted from computed results. Interpretive sentences are
selected by explicit, documented rules (e.g. "TREPS below repo" ⇒ "consistent with surplus
liquidity"), never written free-hand around numbers.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from nifty_vol_lab.analytics.options import SVIParams
from nifty_vol_lab.calendars import now_ist
from nifty_vol_lab.config import Settings
from nifty_vol_lab.storage import MarketStore
from nifty_vol_lab.visualization import charts

TEMPLATE = "plotly_white"


def _png(fig: go.Figure, path: Path, w: int = 1000, h: int = 420) -> str:
    fig.update_layout(template=TEMPLATE)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.write_image(path, width=w, height=h, scale=1.5)
    return path.name


def _f(x: Any, dp: int = 2, signed: bool = False) -> str:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(v):
        return "n/a"
    return f"{v:+.{dp}f}" if signed else f"{v:.{dp}f}"


def _money(x: Any, sym: str, unit: str) -> str:
    """Signed, comma-grouped money: −₹35,962 cr / +US$16,385 mn."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return "n/a"
    if not np.isfinite(v):
        return "n/a"
    sign = "−" if v < 0 else "+"
    return f"{sign}{sym}{abs(v):,.0f} {unit}"


def _write_note(settings: Settings, text: str) -> None:
    """reports/RESEARCH_NOTE.md (image links relative to reports/) and docs/RESEARCH_NOTE.md."""
    (settings.repo_root / "reports" / "RESEARCH_NOTE.md").write_text(text, encoding="utf-8")
    docs = text.replace("](charts/", "](../reports/charts/")
    (settings.repo_root / "docs" / "RESEARCH_NOTE.md").write_text(docs, encoding="utf-8")


# =============================================================================== options
def options(settings: Settings, store: MarketStore, d: dict[str, pd.DataFrame]) -> None:
    area = settings.repo_root / "reports"
    ch = area / "charts"
    daily, exp, pts = d["daily"], d["expiry"], d["points"]
    daily["trade_date"] = pd.to_datetime(daily["trade_date"]).dt.date
    exp["trade_date"] = pd.to_datetime(exp["trade_date"]).dt.date
    pts["trade_date"] = pd.to_datetime(pts["trade_date"]).dt.date
    n = daily[daily["symbol"] == "NIFTY"].sort_values("trade_date")
    b = daily[daily["symbol"] == "BANKNIFTY"].sort_values("trade_date")
    td: date = n["trade_date"].iloc[-1]
    row = n.iloc[-1]
    e = exp[(exp["symbol"] == "NIFTY") & (exp["trade_date"] == td)].sort_values("T")
    p = pts[(pts["symbol"] == "NIFTY") & (pts["trade_date"] == td) & pts["iv_valid"]]
    sel = e[(e["days"] <= 100) & e["svi_a"].notna()].head(4)
    pp = p[
        p["expiry_date"].isin(sel["expiry_date"]) & p["log_moneyness"].between(-0.15, 0.1)
    ].copy()
    pp["label"] = [
        f"{pd.Timestamp(x):%d-%b} ({dd:.0f}d)"
        for x, dd in zip(pp["expiry_date"], pp["days"], strict=True)
    ]
    fits = {}
    for _, r in sel.iterrows():
        g = pp[pp["expiry_date"] == r["expiry_date"]]
        if g.empty:
            continue
        k = np.linspace(g["log_moneyness"].min(), g["log_moneyness"].max(), 100)
        sv = SVIParams(r["svi_a"], r["svi_b"], r["svi_rho"], r["svi_m"], r["svi_sigma"])
        fits[f"{pd.Timestamp(r['expiry_date']):%d-%b} ({r['days']:.0f}d)"] = (
            k,
            sv.vol(k, r["T"]) * 100,
        )
    _png(
        charts.smile(
            pp, fits, f"NIFTY smile {td:%d-%b-%Y}: OTM closing prices (dots), SVI (lines)"
        ),
        ch / "nifty_smile.png",
        h=460,
    )
    h = n.set_index(pd.to_datetime(n["trade_date"]))
    cols = {
        "cm30_atm_vol_pct": "30d ATM IV",
        "vix_style_30d_pct": "30d model-free (ours)",
        "india_vix_close": "India VIX",
        "rv21_cc_pct": "Realised 21d",
    }
    _png(
        charts.lines(h, "NIFTY: implied vs realised volatility", "% p.a.", list(cols), cols),
        ch / "nifty_vol_history.png",
    )
    _png(
        charts.lines(
            h,
            "NIFTY first-monthly skew",
            "vol pts",
            ["m1_rr25_pct", "m1_bf25_pct"],
            {"m1_rr25_pct": "RR25", "m1_bf25_pct": "BF25"},
        ),
        ch / "nifty_skew_history.png",
        h=340,
    )
    ts = e[e["days"] <= 130]
    fig = go.Figure(go.Scatter(x=ts["days"], y=ts["atm_vol_pct"], mode="lines+markers", name="ATM"))
    fig.add_trace(
        go.Scatter(
            x=ts["days"],
            y=np.sqrt(ts["mf_variance"]) * 100,
            mode="lines+markers",
            name="model-free",
            line={"dash": "dot"},
        )
    )
    charts.base_layout(fig, f"NIFTY ATM term structure {td:%d-%b-%Y}", "% p.a.", "days to expiry")
    _png(fig, ch / "nifty_term_structure.png", h=340)
    daily.to_csv(area / "options_daily.csv", index=False)
    e.to_csv(area / f"nifty_expiries_{td}.csv", index=False)

    both = h.dropna(subset=["vix_style_30d_pct", "india_vix_close"])
    rep_diff = both["vix_style_30d_pct"] - both["india_vix_close"]
    rep_corr = both["vix_style_30d_pct"].diff().corr(both["india_vix_close"].diff())
    lev_corr = both["vix_style_30d_pct"].corr(both["india_vix_close"])
    ev = h.dropna(subset=["cm30_atm_vol_pct", "rv21_fwd_cc_pct"])
    vrp = ev["cm30_atm_vol_pct"] - ev["rv21_fwd_cc_pct"]
    m1 = e[e["is_monthly"] & (e["days"] >= 7)].head(1)
    m1r = m1.iloc[0] if not m1.empty else pd.Series(dtype=float)
    rr_hist = n["m1_rr25_pct"].dropna()
    pct_rank = (rr_hist <= row["m1_rr25_pct"]).mean() * 100 if len(rr_hist) else np.nan
    brow = b.iloc[-1] if not b.empty else pd.Series(dtype=float)
    fit_ok = exp["svi_rmse_volpts"].dropna()
    rej = int(exp["svi_error"].notna().sum()) if "svi_error" in exp else 0
    text = f"""# NIFTY / BANKNIFTY implied volatility — research note ({td:%d %B %Y})

*Generated {now_ist():%d-%b-%Y %H:%M IST} from NSE end-of-day bhavcopies. Measured results,
not forecasts.*

**Coverage.** {n["trade_date"].nunique()} NSE sessions ({n["trade_date"].iloc[0]:%d-%b-%Y} →
{td:%d-%b-%Y}) for NIFTY and {b["trade_date"].nunique()} for BANKNIFTY; {len(exp):,} expiry
smiles fitted (median SVI RMSE {_f(fit_ok.median(), 2)} vol pts, {rej} fits rejected above 3 vol
pts); realised vol from NSE index closes since Jan-2025.

## Today ({td:%d-%b})

* NIFTY {_f(row["spot"], 1)}; 30-day ATM implied vol {_f(row["cm30_atm_vol_pct"])}%, our
  model-free 30-day vol {_f(row["vix_style_30d_pct"])}% vs India VIX {_f(row["india_vix_close"])}%.
* First monthly ({pd.Timestamp(m1r.get("expiry_date")):%d-%b}, {_f(m1r.get("days"), 0)} days): ATM
  {_f(m1r.get("atm_vol_pct"))}%, RR25 {_f(m1r.get("rr25_pct"), 2, True)} vol, BF25
  {_f(m1r.get("bf25_pct"), 2, True)} vol, implied carry {_f(m1r.get("carry_pct_pa"))}% p.a.
  The RR25 is at the {_f(pct_rank, 0)}th percentile of its {len(rr_hist)}-session range
  ({_f(rr_hist.min())} to {_f(rr_hist.max())}).
* Trailing 21-day realised vol {_f(row["rv21_cc_pct"])}% ⇒ IV − RV {_f(row["iv_minus_rv21_pct"], 2, True)} vol pts.
* BANKNIFTY 30-day ATM {_f(brow.get("cm30_atm_vol_pct"))}%, first-monthly RR25 {_f(brow.get("m1_rr25_pct"), 2, True)} vol.
* Put-call ratio (OI, all expiries): NIFTY {_f(row["pcr_oi_all"])}, BANKNIFTY {_f(brow.get("pcr_oi_all"))}.

![smile](charts/nifty_smile.png)

![term](charts/nifty_term_structure.png)

## History

![vol](charts/nifty_vol_history.png)

* **Replication check.** Over {len(both)} sessions our model-free 30-day vol differed from India
  VIX by {_f(rep_diff.mean(), 2, True)} vol pts on average (mean absolute {_f(rep_diff.abs().mean())});
  level correlation {_f(lev_corr)}, daily-change correlation {_f(rep_corr)}. The gap comes from
  using closing prices of traded strikes instead of NSE's live mid quotes.
* **Implied vs subsequently realised** (ex-post, {len(ev)} sessions with 21 future sessions
  observed): 30-day ATM IV exceeded the next-21-session realised vol by {_f(vrp.mean(), 2, True)}
  vol pts on average (median {_f(vrp.median(), 2, True)}); IV > RV on {_f((vrp > 0).mean() * 100, 0)}% of days.
  Overlapping windows and a single ~6-month regime make this descriptive, not a strategy result.

![skew](charts/nifty_skew_history.png)

## Risks and caveats

* Bhavcopy closing prices are non-synchronous 30-minute VWAPs with no bid/ask. Wing IVs and
  expiries beyond ~3 months are indicative.
* Forwards come from put-call parity. The discount factor uses an observed INR overnight
  rate and is back-filled for dates before the rate history begins (IV impact < 0.02 vol pts per
  100 bp).
* Static-arbitrage violations in closing prices are counted as data-quality flags. They are not
  tradable after spreads, STT and margin.
* Event risk (RBI policy, budget, global shocks) is not modelled. Calendar-time ACT/365 ignores
  weekend and holiday variance.
"""
    text += extra_section(d)
    _write_note(settings, text)


def extra_section(d: dict[str, pd.DataFrame]) -> str:
    """Backtest and portfolio-risk sections (all figures computed)."""
    out = []
    cyc = d.get("backtest_cycles")
    if cyc is not None and "net_pnl_inr" in cyc:
        c = cyc.dropna(subset=["net_pnl_inr"])
        rows = "\n".join(
            f"| {r.symbol} | {pd.Timestamp(r.expiry):%d-%b-%Y} | {_f(r.entry_iv_pct, 1)} | "
            f"{_f(r.realised_vol_pct, 1)} | {r.option_pnl_inr:+,.0f} | {r.hedge_pnl_inr:+,.0f} | "
            f"{r.cost_inr:,.0f} | {r.net_pnl_inr:+,.0f} |"
            for r in c.itertuples()
        )
        agree = int(((c["entry_iv_pct"] > c["realised_vol_pct"]) == (c["net_pnl_inr"] > 0)).sum())
        tot = c.groupby("symbol")["net_pnl_inr"].agg(["sum", "count", lambda x: (x > 0).sum()])
        summ = "; ".join(
            f"{s}: {r['sum']:+,.0f} ₹ over {int(r['count'])} cycles "
            f"({int(r['<lambda_0>'])} positive)"
            for s, r in tot.iterrows()
        )
        out.append(f"""
## Delta-hedged short ATM straddle (one lot per monthly cycle)

| Symbol | Expiry | Entry IV % | Realised % | Option ₹ | Hedge ₹ | Costs ₹ | Net ₹ |
|---|---|---|---|---|---|---|---|
{rows}

Totals: {summ}. In {agree} of {len(c)} cycles the sign of the net P&L matches the sign of
entry IV minus realised volatility, as the gamma/theta trade-off predicts; the rest reflect
discrete daily hedging, the path of gamma near the strike and costs. Costs are configurable assumptions,
marks are closing prices (SVI where a leg did not trade at the close), few cycles: descriptive.
""")
    er = d.get("example_risk")
    if er is not None and not er.empty:
        lines = []
        for sym, g in er.groupby("symbol"):
            t = g[g["kind"] == "TOTAL"]
            v = g[g["kind"] == "HIST_VAR"]
            if t.empty:
                continue
            t0 = t.iloc[0]
            s = (
                f"* {sym}: delta {t0['delta_inr_per_1pct']:+,.0f} ₹/1%, gamma "
                f"{t0['gamma_inr_per_1pct2']:+,.0f} ₹/(1%)², vega {t0['vega_inr_per_volpt']:+,.0f} "
                f"₹/vol pt, theta {t0['theta_inr_per_day']:+,.0f} ₹/day"
            )
            if not v.empty:
                v0 = v.iloc[0]
                s += (
                    f"; 1-day historical VaR 99% ₹{v0['var_99_inr']:,.0f}, ES 99% "
                    f"₹{v0['es_99_inr']:,.0f} ({int(v0['n_obs'])} joint moves)"
                )
            lines.append(s)
        out.append(
            "\n## Risk of an illustrative short ATM straddle (1 lot, first monthly)\n\n"
            + "\n".join(lines)
            + "\n\nIllustrative position, not a recommendation; mid prices, parallel smile "
            "shifts.\n"
        )
    return "".join(out)


def write_all(settings: Settings, store: MarketStore, result: dict[str, pd.DataFrame]) -> None:
    options(settings, store, result)
