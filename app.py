"""Options Lab — Streamlit terminal. Layout only; all numbers come from nifty_vol_lab.pipeline.

Run:  uv run streamlit run app.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from nifty_vol_lab import pricing
from nifty_vol_lab.analytics.options import SVIParams, max_pain, option_chain, put_call_ratios
from nifty_vol_lab.visualization import app_support as A
from nifty_vol_lab.visualization import charts, ui
from nifty_vol_lab.visualization import formatting as fmt

HERE = Path(__file__).parent
P = "nifty_vol_lab"

ui.page_setup(
    "Options Lab · NIFTY / BANKNIFTY implied volatility",
    "NSE F&O end-of-day bhavcopy → put-call-parity forwards → Black-76 implied vols "
    f"(C++ core, backend: {pricing.BACKEND}) → SVI smiles → term structure & history",
)

data = A.require(P, ["daily", "expiry", "points"])
daily, expiry, points = data["daily"], data["expiry"], data["points"]
for df in (daily, expiry, points):
    if "trade_date" in df:
        df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
expiry["expiry_date"] = pd.to_datetime(expiry["expiry_date"]).dt.date
if not points.empty:
    points["expiry_date"] = pd.to_datetime(points["expiry_date"]).dt.date

c1, c2, _ = st.columns([1.2, 1.6, 4])
symbols = sorted(daily["symbol"].unique(), key=lambda s: (s != "NIFTY", s))
sym = c1.radio("Underlying", symbols, horizontal=True, label_visibility="collapsed")
d_sym = daily[daily["symbol"] == sym].sort_values("trade_date")
point_dates = (
    sorted(points.loc[points["symbol"] == sym, "trade_date"].unique()) if not points.empty else []
)
td = c2.selectbox(
    "Trade date",
    list(reversed(point_dates)) or [d_sym["trade_date"].iloc[-1]],
    format_func=lambda d: d.strftime("%a %d-%b-%Y"),
    label_visibility="collapsed",
)

ui.freshness_banner(
    A.freshness_rows(
        (
            ("NSE derivatives & indices", "NSE.IDX.NIFTY_50"),
            ("India VIX", "NSE.IDX.INDIA_VIX"),
            ("INR rates for DF", "CCIL.MM."),
        )
    )
)

row = d_sym[d_sym["trade_date"] == td].iloc[-1]
prev = d_sym[d_sym["trade_date"] < td].iloc[-1] if (d_sym["trade_date"] < td).any() else None


def delta(col: str, unit: str = "vol", dp: int = 2) -> tuple[str, int]:
    if prev is None or pd.isna(row.get(col)) or pd.isna(prev.get(col)):
        return "", 0
    d = float(row[col]) - float(prev[col])
    return f"{d:+.{dp}f} {unit} d/d", (1 if d > 0 else -1 if d < 0 else 0)


kpis = [
    ui.KPI(f"{sym} spot", fmt.points(row["spot"]), *delta("spot", "pts", 1)),
    ui.KPI(
        "30d ATM IV",
        fmt.vol(row.get("cm30_atm_vol_pct")),
        *delta("cm30_atm_vol_pct"),
        help=str(row.get("cm30_note")),
    ),
    ui.KPI(
        "30d model-free vol",
        fmt.vol(row.get("vix_style_30d_pct"))
        if pd.notna(row.get("vix_style_30d_pct"))
        else "n/a (no expiry < 30d)",
        *delta("vix_style_30d_pct"),
        help="VIX-style variance replication from closing prices (this project)",
    ),
]
if sym == "NIFTY":
    kpis.append(
        ui.KPI(
            "India VIX (NSE close)", fmt.vol(row.get("india_vix_close")), *delta("india_vix_close")
        )
    )
kpis += [
    ui.KPI(
        "1st monthly RR25",
        fmt.vol(row.get("m1_rr25_pct")),
        *delta("m1_rr25_pct"),
        help="σ(25Δ call) − σ(25Δ put); negative = puts richer",
    ),
    ui.KPI("1st monthly BF25", fmt.vol(row.get("m1_bf25_pct")), *delta("m1_bf25_pct")),
    ui.KPI(
        "Realised vol 21d",
        fmt.vol(row.get("rv21_cc_pct")),
        *delta("rv21_cc_pct"),
        help="close-to-close, annualised with observed trading days/year",
    ),
    ui.KPI("IV − RV (30d vs 21d)", fmt.vol(row.get("iv_minus_rv21_pct"))),
    ui.KPI(
        "PCR (OI, all expiries)",
        f"{row.get('pcr_oi_all', np.nan):.2f}",
        *delta("pcr_oi_all", "", 2),
    ),
]
ui.kpi_strip(kpis)

tabs = st.tabs(
    [
        "Overview",
        "Surface",
        "History",
        "Positioning",
        "Pricer (C++)",
        "Methodology",
        "Data quality",
        "Delta-hedged backtest",
        "Portfolio risk",
    ]
)
e_day = expiry[(expiry["symbol"] == sym) & (expiry["trade_date"] == td)].sort_values("T")
p_day = (
    points[(points["symbol"] == sym) & (points["trade_date"] == td) & points["iv_valid"]]
    if not points.empty
    else pd.DataFrame()
)


def svi_curve(r: pd.Series, k: np.ndarray) -> np.ndarray:
    p = SVIParams(r["svi_a"], r["svi_b"], r["svi_rho"], r["svi_m"], r["svi_sigma"])
    return p.vol(k, r["T"]) * 100


# ------------------------------------------------------------------------------------ overview
with tabs[0]:
    a, b = st.columns([1, 1.25])
    with a:
        ts = e_day[e_day["days"] <= 130]
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=ts["days"],
                y=ts["atm_vol_pct"],
                mode="lines+markers",
                name="ATM-forward IV",
                text=[
                    f"{e:%d-%b}{' (monthly)' if m else ''}"
                    for e, m in zip(ts["expiry_date"], ts["is_monthly"], strict=True)
                ],
                hovertemplate="%{text}: %{y:.2f}%<extra></extra>",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=ts["days"],
                y=np.sqrt(ts["mf_variance"]) * 100,
                mode="lines+markers",
                name="Model-free vol",
                line={"dash": "dot"},
                hovertemplate="%{y:.2f}%<extra></extra>",
            )
        )
        charts.base_layout(fig, "ATM term structure", "Implied vol (% p.a.)", "Days to expiry")
        ui.chart(fig, "ts")
        fig2 = charts.bars(
            [f"{e:%d-%b}" for e in ts["expiry_date"]],
            ts["rr25_pct"],
            "25Δ risk reversal by expiry",
            "RR25 (vol pts)",
            hover_fmt=".2f",
            height=230,
        )
        ui.chart(fig2, "rr")
    with b:
        opts = [e for e in e_day["expiry_date"] if (e - td).days <= 130]
        chosen = st.multiselect(
            "Expiries",
            opts,
            default=opts[:4],
            format_func=lambda e: f"{e:%d-%b-%Y} ({(e - td).days}d)",
        )
        if not p_day.empty and chosen:
            pts = p_day[p_day["expiry_date"].isin(chosen)].copy()
            pts["label"] = [
                f"{e:%d-%b} ({d:.0f}d)"
                for e, d in zip(pts["expiry_date"], pts["days"], strict=True)
            ]
            pts = pts[pts["log_moneyness"].between(-0.25, 0.2)]
            fits = {}
            for _, r in e_day[e_day["expiry_date"].isin(chosen)].iterrows():
                if pd.notna(r.get("svi_a")):
                    g = pts[pts["expiry_date"] == r["expiry_date"]]
                    if g.empty:
                        continue
                    k = np.linspace(g["log_moneyness"].min(), g["log_moneyness"].max(), 120)
                    fits[f"{r['expiry_date']:%d-%b} ({r['days']:.0f}d)"] = (k, svi_curve(r, k))
            ui.chart(
                charts.smile(
                    pts, fits, "Smile: market OTM quotes (dots) and SVI fit (lines)", height=470
                ),
                "smile",
            )
    m1 = e_day[e_day["is_monthly"] & (e_day["days"] >= 7)].head(1)
    bullets = [
        f"Forward for each expiry from put-call parity; discount rate "
        f"{row['rate_pct']:.2f}% from {row['rate_source']}."
    ]
    if not m1.empty:
        r = m1.iloc[0]
        bullets.append(
            f"First monthly ({r['expiry_date']:%d-%b}, {r['days']:.0f}d): ATM {r['atm_vol_pct']:.2f}%, "
            f"RR25 {r['rr25_pct']:+.2f} vol, BF25 {r['bf25_pct']:+.2f} vol, implied carry "
            f"{r['carry_pct_pa']:.2f}% p.a., SVI RMSE {r['svi_rmse_volpts']:.2f} vol pts on "
            f"{int(r['n_quotes'])} quotes."
        )
    if pd.notna(row.get("iv_minus_rv21_pct")):
        bullets.append(
            f"30-day ATM IV is {row['iv_minus_rv21_pct']:+.2f} vol pts versus trailing "
            "21-day realised vol (descriptive; not a forecast of option P&L)."
        )
    st.markdown("\n".join(f"- {b}" for b in bullets))

# ------------------------------------------------------------------------------------ surface
with tabs[1]:
    surf = e_day[(e_day["days"] <= 130) & e_day["svi_a"].notna()]
    if len(surf) >= 2:
        k = np.linspace(-0.12, 0.08, 41)
        z = np.vstack([svi_curve(r, k) for _, r in surf.iterrows()])
        a, b = st.columns([1.2, 1])
        with a:
            ui.chart(
                charts.surface3d(
                    k, surf["days"].to_numpy(), z, "SVI-interpolated surface (≤130 days)"
                ),
                "surf3d",
            )
        with b:
            hm = pd.DataFrame(
                z, index=[f"{d:.0f}d" for d in surf["days"]], columns=[f"{x:+.2f}" for x in k]
            )
            ui.chart(
                charts.heatmap(
                    hm.iloc[:, ::4],
                    "IV by expiry × log-moneyness (%)",
                    "IV %",
                    "ln(K/F)",
                    "Expiry",
                    height=460,
                ),
                "hm",
            )
    cols = [
        "expiry_date",
        "days",
        "is_monthly",
        "forward",
        "method",
        "n_pairs",
        "forward_mad",
        "carry_pct_pa",
        "atm_vol_pct",
        "rr25_pct",
        "bf25_pct",
        "svi_rmse_volpts",
        "n_quotes",
        "mf_strikes",
        "box_rate_pct",
        "arb_call_convexity",
        "arb_put_convexity",
    ]
    tbl = e_day[[c for c in cols if c in e_day]].round(3)
    st.dataframe(tbl, width="stretch", hide_index=True)
    ui.note(
        "forward_mad: dispersion (index pts) of per-strike parity forwards. box_rate_pct: "
        "rate implied by the C−P vs K slope — a diagnostic only; noisy because closing prices "
        "are not synchronous. arb_*: static-arbitrage violations in closing prices (> 1 tick) "
        "— data-quality signals, not executable trades (no bid/ask, no costs)."
    )
    ui.download_csv(tbl, "Export expiry table (CSV)", f"{sym}_{td}_expiries.csv")

# ------------------------------------------------------------------------------------ history
with tabs[2]:
    h = d_sym.set_index(pd.to_datetime(d_sym["trade_date"]))
    cols = {
        "cm30_atm_vol_pct": "30d ATM IV",
        "vix_style_30d_pct": "30d model-free (ours)",
        "rv21_cc_pct": "Realised 21d (trailing)",
    }
    if sym == "NIFTY":
        cols["india_vix_close"] = "India VIX (NSE)"
    ui.chart(
        charts.lines(
            h, "Implied vs realised volatility", "Vol (% p.a.)", list(cols), cols, height=340
        ),
        "hist_vol",
    )
    a, b = st.columns(2)
    with a:
        ui.chart(
            charts.lines(
                h,
                "First-monthly skew metrics",
                "Vol pts",
                ["m1_rr25_pct", "m1_bf25_pct"],
                {"m1_rr25_pct": "RR25", "m1_bf25_pct": "BF25"},
                height=280,
            ),
            "hist_skew",
        )
    with b:
        ui.chart(
            charts.lines(
                h,
                "Put-call ratio (open interest, all expiries)",
                "Ratio",
                ["pcr_oi_all"],
                {"pcr_oi_all": "PCR (OI)"},
                height=280,
            ),
            "hist_pcr",
        )
    ev = h.dropna(subset=["cm30_atm_vol_pct", "rv21_fwd_cc_pct"])
    if len(ev) >= 10:
        spread = ev["cm30_atm_vol_pct"] - ev["rv21_fwd_cc_pct"]
        st.markdown(
            f"**Ex-post check** over {len(ev)} sessions where the next 21 sessions have been "
            f"observed: 30d ATM IV exceeded subsequently realised vol by "
            f"{spread.mean():+.2f} vol pts on average (median {spread.median():+.2f}; "
            f"IV > RV on {(spread > 0).mean() * 100:.0f}% of days)."
        )
        ui.note(
            "Uses future realised volatility by construction, so it is an evaluation, never a "
            "signal available at the time. Short sample; one regime; before costs."
        )
    if sym == "NIFTY" and "india_vix_close" in h:
        both = h.dropna(subset=["vix_style_30d_pct", "india_vix_close"])
        if len(both) > 5:
            diff = both["vix_style_30d_pct"] - both["india_vix_close"]
            st.markdown(
                f"**Replication check**: our model-free 30-day vol vs India VIX close — "
                f"mean difference {diff.mean():+.2f} vol pts, mean absolute "
                f"{diff.abs().mean():.2f}, correlation of daily changes "
                f"{both['vix_style_30d_pct'].diff().corr(both['india_vix_close'].diff()):.2f}"
                f" ({len(both)} sessions)."
            )
    ui.download_csv(h.reset_index(drop=True), "Export daily history (CSV)", f"{sym}_daily.csv")

# ------------------------------------------------------------------------------------ positioning
with tabs[3]:
    store = A.open_store()
    if store is not None:
        panel = store.read_panel("nse_fo_index", start=td, end=td, where="symbol = ?", params=[sym])
        chain = option_chain(panel, sym, td) if not panel.empty else pd.DataFrame()
        if not chain.empty:
            exps = sorted(chain["expiry_date"].unique())
            e_sel = st.selectbox(
                "Expiry", exps, index=0, format_func=lambda e: f"{e:%d-%b-%Y} ({(e - td).days}d)"
            )
            g = chain[chain["expiry_date"] == e_sel]
            oi = g.pivot_table(
                index="strike", columns="option_type", values="oi_contracts", aggfunc="sum"
            ).fillna(0)
            spot = float(g["underlying_price"].iloc[0])
            oi = oi[(oi.index > spot * 0.9) & (oi.index < spot * 1.1)]
            fig = go.Figure()
            fig.add_trace(
                go.Bar(
                    x=oi.index, y=oi.get("CE", 0), name="Call OI", marker_color=charts.PALETTE[0]
                )
            )
            fig.add_trace(
                go.Bar(
                    x=oi.index,
                    y=-oi.get("PE", 0),
                    name="Put OI (shown negative)",
                    marker_color=charts.PALETTE[1],
                )
            )
            fig.add_vline(x=spot, line_dash="dot", annotation_text="spot")
            mp = max_pain(g)
            fig.add_vline(x=mp, line_dash="dash", annotation_text="max pain")
            charts.base_layout(
                fig,
                f"Open interest by strike — {e_sel:%d-%b-%Y}",
                "Open interest (contracts)",
                "Strike",
                height=380,
            )
            fig.update_layout(barmode="relative", hovermode="x")
            ui.chart(fig, "oi")
            ui.note(
                "Max pain is the strike that minimises total intrinsic value paid to option "
                "holders. It is a descriptive positioning statistic; there is no reliable "
                "evidence that index settlement gravitates to it."
            )
            st.dataframe(put_call_ratios(chain).round(3), width="stretch", hide_index=True)

# ------------------------------------------------------------------------------------ pricer
with tabs[4]:
    st.markdown(
        f"Black-76 on a forward, priced by the **{pricing.BACKEND}** backend and "
        "cross-checked against the independent NumPy/SciPy reference implementation."
    )
    c = st.columns(6)
    F = c[0].number_input("Forward F", value=float(row["spot"]), step=50.0)
    K = c[1].number_input("Strike K", value=float(round(row["spot"] / 50) * 50), step=50.0)
    days = c[2].number_input("Days to expiry", value=30.0, min_value=0.5, step=1.0)
    sig = (
        c[3].number_input(
            "Vol (% p.a.)", value=float(row.get("cm30_atm_vol_pct") or 15.0), step=0.5
        )
        / 100
    )
    r = c[4].number_input("Rate (% p.a.)", value=float(row["rate_pct"]), step=0.25) / 100
    cp = 1 if c[5].radio("Type", ["Call", "Put"], horizontal=True) == "Call" else -1
    T = days / 365
    dfac = float(np.exp(-r * T))
    ref = pricing.reference
    res = []
    for name, fn_c, fn_r in [
        (
            "Price (index pts)",
            lambda: pricing.black76_price(F, K, T, sig, dfac, cp),
            lambda: ref.black76_price(F, K, T, sig, dfac, cp),
        ),
        (
            "Delta (∂V/∂F)",
            lambda: pricing.black76_delta(F, K, T, sig, dfac, cp),
            lambda: ref.black76_delta(F, K, T, sig, dfac, cp),
        ),
        (
            "Gamma (per pt)",
            lambda: pricing.black76_gamma(F, K, T, sig, dfac),
            lambda: ref.black76_gamma(F, K, T, sig, dfac),
        ),
        (
            "Vega (per vol pt)",
            lambda: pricing.black76_vega(F, K, T, sig, dfac) / 100,
            lambda: ref.black76_vega(F, K, T, sig, dfac) / 100,
        ),
        (
            "Theta (per day)",
            lambda: pricing.black76_theta(F, K, T, sig, dfac, cp) / 365,
            lambda: ref.black76_theta(F, K, T, sig, dfac, cp) / 365,
        ),
        (
            "Vanna",
            lambda: pricing.black76_vanna(F, K, T, sig, dfac),
            lambda: ref.black76_vanna(F, K, T, sig, dfac),
        ),
        (
            "Volga",
            lambda: pricing.black76_volga(F, K, T, sig, dfac),
            lambda: ref.black76_volga(F, K, T, sig, dfac),
        ),
    ]:
        a_, b_ = float(np.asarray(fn_c())), float(np.asarray(fn_r()))
        res.append(
            {
                "quantity": name,
                pricing.BACKEND: a_,
                "python-reference": b_,
                "abs diff": abs(a_ - b_),
            }
        )
    st.dataframe(pd.DataFrame(res), width="stretch", hide_index=True)
    px = res[0][pricing.BACKEND]
    iv = float(np.asarray(pricing.black76_implied_vol(px, F, K, T, dfac, cp)))
    st.markdown(
        f"Round trip: implied vol of that price = **{iv * 100:.6f}%** (input {sig * 100:.6f}%)."
    )

with tabs[5]:
    ui.markdown_file(HERE / "docs" / "METHODOLOGY.md")
with tabs[6]:
    f, v, fr, raw = A.dq_tables(
        ("nse_fo_bhavcopy", "nse_index_close", "ccil_money_market", "rbi_mmo"),
        ("NSE.IDX.NIFTY", "NSE.IDX.INDIA_VIX", "CCIL.MM.", "RBI.MMO.TREPS"),
    )
    ui.data_quality_section(f, v, fr, raw)
    st.markdown("### Discount-rate source by date")
    st.dataframe(
        d_sym[["trade_date", "rate_pct", "rate_source"]].tail(30),
        width="stretch",
        hide_index=True,
    )


# ------------------------------------------------------------------------------ backtest
with tabs[7]:
    cyc = A.derived(P, "backtest_cycles")
    bt = A.derived(P, "backtest_daily")
    cfg = A.settings().backtest
    side_txt = "short" if cfg.side < 0 else "long"
    st.markdown(
        f"**Delta-hedged {side_txt} ATM straddle**, one lot, one cycle per monthly expiry; hedged "
        "daily at the close with the same-expiry future. Cost assumptions (configurable, not "
        f"data): option half-spread {cfg.option_half_spread_points} pts/unit, futures "
        f"{cfg.futures_cost_bp} bp of notional per unit traded, STT "
        f"{cfg.stt_sell_option_pct}% of premium sold."
    )
    if cyc is None or "net_pnl_inr" not in cyc:
        st.info("Backtest not available (needs complete monthly cycles in the loaded data).")
    else:
        c = cyc[cyc["symbol"] == sym].dropna(subset=["net_pnl_inr"]).copy()
        c["expiry"] = pd.to_datetime(c["expiry"]).dt.date
        ui.kpi_strip(
            [
                ui.KPI("Cycles", f"{len(c)}"),
                ui.KPI("Net P&L, all cycles (₹/lot)", f"{c['net_pnl_inr'].sum():+,.0f}"),
                ui.KPI("Net P&L per cycle (₹)", f"{c['net_pnl_inr'].mean():+,.0f}"),
                ui.KPI("Winning cycles", f"{(c['net_pnl_inr'] > 0).sum()} / {len(c)}"),
                ui.KPI(
                    "Avg entry IV − realised",
                    fmt.vol((c["entry_iv_pct"] - c["realised_vol_pct"]).mean()),
                ),
            ]
        )
        fig = go.Figure()
        labels = [f"{e:%b-%y}" for e in c["expiry"]]
        for col, name in (
            ("option_pnl_inr", "Option P&L"),
            ("hedge_pnl_inr", "Hedge P&L"),
            ("cost_inr", "Costs (−)"),
        ):
            vals = -c[col] if col == "cost_inr" else c[col]
            fig.add_trace(go.Bar(x=labels, y=vals, name=name))
        fig.add_trace(go.Scatter(x=labels, y=c["net_pnl_inr"], name="Net", mode="lines+markers"))
        charts.base_layout(fig, "P&L decomposition by cycle (₹ per lot)", "₹", "Expiry", 340)
        fig.update_layout(barmode="relative")
        ui.chart(fig, "bt_cycles")
        if bt is not None and not bt.empty:
            d = bt[bt["symbol"] == sym].copy()
            d["trade_date"] = pd.to_datetime(d["trade_date"])
            d = d.sort_values("trade_date")
            d["cumulative"] = d["net_pnl"].cumsum()
            ui.chart(
                charts.lines(
                    d.set_index("trade_date"),
                    "Cumulative net P&L (₹ per lot)",
                    "₹",
                    ["cumulative"],
                    {"cumulative": "cumulative"},
                    height=260,
                ),
                "bt_cum",
            )
        st.dataframe(c.round(1), hide_index=True, width="stretch")
        ui.note(
            "Marks are closing prices where the leg traded in the closing window, otherwise the "
            "day's SVI model price (counted in model_marked_days). Few cycles, one regime, daily "
            "hedging, no bid/ask or margin cost: descriptive, not evidence of an edge."
        )

# ------------------------------------------------------------------------------ portfolio risk
with tabs[8]:
    from datetime import date as _date

    from nifty_vol_lab.analytics.portfolio_risk import (
        Position,
        greeks,
        historical_var,
        market_state,
        scenario_grid,
    )
    from nifty_vol_lab.errors import InsufficientDataError

    hist = A.derived(P, "risk_history")
    last_td = max(expiry.loc[expiry["symbol"] == sym, "trade_date"])
    state = market_state(expiry, sym, last_td)
    exps = sorted(state.index)
    mon = state[state["is_monthly"] & (state["days"] >= 7)].sort_values("T")
    e0 = mon.index[0] if not mon.empty else exps[0]
    step = 50.0 if sym == "NIFTY" else 100.0
    k0 = float(round(state.loc[e0, "forward"] / step) * step)
    st.markdown(
        f"Market state: **{sym} {last_td:%d-%b-%Y}** close (forwards, discount factors and SVI "
        "smiles from the pipeline). Edit the positions; the default is an illustrative short "
        "ATM straddle, not a recommendation."
    )
    default = pd.DataFrame(
        {
            "expiry": [str(e0)[:10]] * 2,
            "kind": ["CE", "PE"],
            "strike": [k0, k0],
            "lots": [-1.0, -1.0],
        }
    )
    edited = st.data_editor(
        default,
        num_rows="dynamic",
        width="stretch",
        key=f"pos_{sym}",
        column_config={
            "expiry": st.column_config.SelectboxColumn(
                options=[str(e)[:10] for e in exps], required=True
            ),
            "kind": st.column_config.SelectboxColumn(options=["CE", "PE", "FUT"], required=True),
            "strike": st.column_config.NumberColumn(step=step),
            "lots": st.column_config.NumberColumn(step=1.0, help="+ long / − short"),
        },
    )
    lot_size = 65.0 if sym == "NIFTY" else 30.0
    try:
        positions = [
            Position(
                _date.fromisoformat(str(r.expiry)[:10]), str(r.kind), float(r.strike), float(r.lots)
            )
            for r in edited.dropna().itertuples(index=False)
            if float(r.lots) != 0
        ]
        g = greeks(positions, state, lot_size)
        tot = g[g["kind"] == "TOTAL"].iloc[0]
        ui.kpi_strip(
            [
                ui.KPI("Value (₹)", f"{tot['value_inr']:+,.0f}"),
                ui.KPI("Delta ₹ / 1% move", f"{tot['delta_inr_per_1pct']:+,.0f}"),
                ui.KPI("Gamma ₹ / (1% move)²", f"{tot['gamma_inr_per_1pct2']:+,.0f}"),
                ui.KPI("Vega ₹ / vol pt", f"{tot['vega_inr_per_volpt']:+,.0f}"),
                ui.KPI("Theta ₹ / day", f"{tot['theta_inr_per_day']:+,.0f}"),
            ]
        )
        st.dataframe(g.round(2), hide_index=True, width="stretch")
        grid = scenario_grid(positions, state, lot_size)
        ui.chart(
            charts.heatmap(
                grid.round(0),
                "Full-revaluation P&L (₹): forward shock × parallel vol shift",
                "₹",
                "Vol shift",
                "Forward shock",
                height=360,
                fmt=",.0f",
                diverging=True,
            ),
            "grid",
        )
        if hist is not None and not hist.empty:
            try:
                v = historical_var(positions, state, lot_size, hist[hist["symbol"] == sym])
                st.markdown(
                    f"**Historical simulation** ({v['n_obs']} joint daily moves of {sym} and its "
                    f"30-day ATM IV): 1-day VaR 95% ₹{v['var_95_inr']:,.0f} · ES 95% "
                    f"₹{v['es_95_inr']:,.0f} · VaR 99% ₹{v['var_99_inr']:,.0f} · ES 99% "
                    f"₹{v['es_99_inr']:,.0f}."
                )
            except InsufficientDataError as exc:
                st.info(str(exc))
        ui.note(
            f"Lot size {lot_size:g} (current NSE contract). Sticky-strike parallel vol shifts; "
            "no skew dynamics; mid prices, no exit costs. VaR uses the loaded history only."
        )
    except (InsufficientDataError, ValueError, KeyError) as exc:
        st.warning(f"Cannot price this portfolio: {exc}")
