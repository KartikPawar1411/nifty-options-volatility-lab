"""Options-lab pipeline: per trade date, per underlying → surface, smile metrics, history.

Outputs (``data/processed/derived/nifty_vol_lab``):

* ``daily``    one row per (trade_date, symbol): 30-day ATM vol, VIX-style vol, India VIX,
               near / first-monthly smile metrics, PCR, realised vols, rate used for DF.
* ``expiry``   one row per (trade_date, symbol, expiry): forward, method, ATM/RR/BF, SVI fit.
* ``points``   every OTM implied-vol point used (latest ``keep_point_days`` sessions).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from nifty_vol_lab.analytics import options as O
from nifty_vol_lab.analytics.timeseries import (
    log_returns,
    parkinson_vol,
    rolling_vol,
    trading_days_per_year,
)
from nifty_vol_lab.config import Settings
from nifty_vol_lab.errors import InsufficientDataError, SchemaChangedError
from nifty_vol_lab.logging import get_logger
from nifty_vol_lab.storage import MarketStore
from nifty_vol_lab.storage import derived as D

log = get_logger("nifty_vol_lab.pipeline")
PROJECT = "nifty_vol_lab"

#: INR rate used for the option discount factor, in order of preference. Overnight rates are
#: preferred for short-dated options; the effect on IV is negligible (see METHODOLOGY.md).
RATE_PRIORITY = ["CCIL.MM.TREP.WAVG", "RBI.MMO.TREPS.WAVG", "CCIL.YTM.TBILL.91D", "RBI.POLICY.REPO"]
INDEX_SERIES = {"NIFTY": "NIFTY_50", "BANKNIFTY": "NIFTY_BANK"}


def external_curve_path(settings: Settings) -> Path | None:
    """Optional risk-free curve exported by indian-gsec-rates-monitor.

    Configured with ``[rates] external_curve_path`` or the ``NIFTYVOL_RISK_FREE_CURVE``
    environment variable. Returns None when unset or when the file does not exist, in which
    case this repository's own CCIL / RBI rate data is used.
    """
    raw_path = os.environ.get("NIFTYVOL_RISK_FREE_CURVE") or settings.rates.external_curve_path
    if not raw_path:
        return None
    path = Path(raw_path).expanduser()
    if not path.is_file():
        log.warning("external_curve_missing", path=str(path))
        return None
    return path


def load_external_curve(path: Path) -> pd.DataFrame:
    """Read the exported curve (Parquet or CSV) and check its documented schema."""
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    need = {"date", "tenor_years", "zero_pct", "compounding"}
    if not need <= set(df.columns):
        raise SchemaChangedError("risk_free_curve", need, set(df.columns))
    if set(df["compounding"].unique()) != {"continuous"}:
        raise SchemaChangedError("risk_free_curve", {"continuous"}, set(df["compounding"]))
    df["date"] = pd.to_datetime(df["date"]).dt.date
    return df.sort_values(["date", "tenor_years"])


def rate_lookup(
    store: MarketStore,
    fallback_pct: float,
    external: pd.DataFrame | None = None,
    tenor_years: float = 0.25,
) -> Callable[[date], tuple[float, str]]:
    """As-of INR rate for a date.

    Order: (1) the external risk-free curve's continuously compounded zero rate at
    ``tenor_years`` on the latest curve date on/before the trade date (if a curve is
    configured); (2) this repository's own observations by ``RATE_PRIORITY``; (3) the
    earliest own observation, labelled 'backfilled'; (4) the configured fallback.

    If the store holds no rate observation on/before the date (history predates the snapshot
    feeds), the earliest available observation is used and the source string says
    'backfilled'. If no rate exists at all, the configured fallback is used and labelled.
    """
    obs = store.observations(RATE_PRIORITY)
    by_sid = {sid: g.sort_values("observation_date") for sid, g in obs.groupby("series_id")}

    def f(d: date) -> tuple[float, str]:
        if external is not None:
            prior_dates = external.loc[external["date"] <= d, "date"]
            if not prior_dates.empty:
                cd = prior_dates.max()
                c = external[external["date"] == cd]
                z = float(np.interp(tenor_years, c["tenor_years"], c["zero_pct"]))
                return z, f"external risk-free curve ({cd:%d-%b-%Y}, {tenor_years}y zero, cont.)"
        for sid in RATE_PRIORITY:
            g = by_sid.get(sid)
            if g is None:
                continue
            prior = g[pd.to_datetime(g["observation_date"]).dt.date <= d]
            if not prior.empty:
                r = prior.iloc[-1]
                return float(r["value"]), f"{sid} ({pd.Timestamp(r['observation_date']):%d-%b-%Y})"
        for sid in RATE_PRIORITY:
            g = by_sid.get(sid)
            if g is not None and not g.empty:
                r = g.iloc[0]
                return float(r["value"]), (
                    f"{sid} ({pd.Timestamp(r['observation_date']):%d-%b-%Y})"
                    " backfilled: no earlier INR rate in store"
                )
        return fallback_pct, "config fallback (no INR rate in store)"

    return f


def analyse_date(
    day: pd.DataFrame,
    symbol: str,
    td: date,
    flt: O.ChainFilter,
    rate: float,
    rate_src: str,
    iv_bounds: tuple[float, float],
) -> tuple[dict[str, object], pd.DataFrame, pd.DataFrame]:
    chain = O.option_chain(day, symbol, td)
    if chain.empty:
        raise InsufficientDataError(f"no {symbol} options on {td}")
    fut = O.futures_for(day, symbol, td)
    monthly = set(fut["expiry_date"]) if not fut.empty else set()
    fwds = O.forwards_for_date(chain, fut, flt, rate, rate_src)
    pts = O.surface_points(chain, fwds, flt, iv_bounds)
    spot = float(chain["underlying_price"].dropna().iloc[0])
    exp_rows = []
    fmap = {f.expiry: f for f in fwds}
    groups = dict(tuple(chain.groupby("expiry_date")))
    for f in fwds:
        row: dict[str, object] = {
            "trade_date": td,
            "symbol": symbol,
            "expiry_date": f.expiry,
            "T": f.T,
            "days": f.T * 365,
            "forward": f.forward,
            "df": f.df,
            "method": f.method,
            "n_pairs": f.n_pairs,
            "forward_mad": f.forward_mad,
            "box_rate_pct": f.box_rate_pct,
            "futures_price": f.futures_price,
            "is_monthly": f.expiry in monthly,
            "carry_pct_pa": (f.forward / spot - 1) / f.T * 100,
        }
        g = pts[(pts["expiry_date"] == f.expiry) & pts["iv_valid"]] if not pts.empty else pts
        row["n_quotes"] = len(g)
        try:
            p, rmse = O.fit_svi(
                g["log_moneyness"].to_numpy(),
                g["iv"].to_numpy(),
                f.T,
                weights=np.sqrt(g["vega"].clip(lower=1e-6).to_numpy()),
            )
            row.update(
                {
                    "svi_a": p.a,
                    "svi_b": p.b,
                    "svi_rho": p.rho,
                    "svi_m": p.m,
                    "svi_sigma": p.sigma,
                    "svi_rmse_volpts": rmse,
                    **O.smile_metrics(p, f.T),
                }
            )
        except (InsufficientDataError, ValueError) as exc:
            row["svi_error"] = str(exc)
        var, n_k = O.model_free_variance(groups[f.expiry], fmap[f.expiry], flt)
        row.update({"mf_variance": var, "mf_strikes": n_k})
        arb = O.static_arbitrage_violations(groups[f.expiry])
        row.update({f"arb_{k}": v for k, v in arb.items()})
        exp_rows.append(row)
    exp = pd.DataFrame(exp_rows)
    metrics: dict[str, object] = {
        "trade_date": td,
        "symbol": symbol,
        "spot": spot,
        "rate_pct": rate,
        "rate_source": rate_src,
        "n_points": int(pts["iv_valid"].sum()) if not pts.empty else 0,
    }
    if not exp.empty and "atm_vol_pct" in exp:
        ok = exp[(exp["days"] <= 400) & exp["atm_vol_pct"].notna()]
        cm, cm_note = O.constant_maturity_atm(ok[["T", "atm_vol_pct"]])
        metrics.update({"cm30_atm_vol_pct": cm, "cm30_note": cm_note})
        metrics["vix_style_30d_pct"] = O.vix_style_30d(
            exp.rename(columns={"mf_variance": "variance"})[["T", "variance"]]
        )
        near = ok.sort_values("T").iloc[0] if not ok.empty else None
        mon = ok[ok["is_monthly"]].sort_values("T")
        mon = mon[mon["days"] >= 7]
        first_m = mon.iloc[0] if not mon.empty else None
        for prefix, r in (("near", near), ("m1", first_m)):
            if r is None:
                continue
            metrics.update(
                {
                    f"{prefix}_expiry": r["expiry_date"],
                    f"{prefix}_days": r["days"],
                    f"{prefix}_atm_vol_pct": r.get("atm_vol_pct"),
                    f"{prefix}_rr25_pct": r.get("rr25_pct"),
                    f"{prefix}_bf25_pct": r.get("bf25_pct"),
                    f"{prefix}_carry_pct_pa": r.get("carry_pct_pa"),
                    f"{prefix}_arb_violations": int(
                        sum(
                            r.get(f"arb_{k}", 0) or 0
                            for k in (
                                "call_monotonic",
                                "call_convexity",
                                "put_monotonic",
                                "put_convexity",
                            )
                        )
                    ),
                }
            )
        if first_m is not None:
            g = groups[first_m["expiry_date"]]
            metrics["m1_max_pain"] = O.max_pain(g)
    pcr = O.put_call_ratios(chain)
    metrics["pcr_oi_all"] = float(pcr["put_oi"].sum() / max(pcr["call_oi"].sum(), 1))
    metrics["pcr_volume_all"] = float(pcr["put_volume"].sum() / max(pcr["call_volume"].sum(), 1))
    if not pts.empty:
        pts = pts.assign(trade_date=td, symbol=symbol)
    return metrics, exp, pts


def realised_vol(store: MarketStore, symbol: str) -> pd.DataFrame:
    slug = INDEX_SERIES[symbol]
    ids = [f"NSE.IDX.{slug}.{f}" for f in ("OPEN", "HIGH", "LOW", "CLOSE")]
    w = store.wide(ids)
    if w.empty or len(w.columns) < 4:
        return pd.DataFrame()
    w = w.rename(columns={c: c.rsplit(".", 1)[-1].lower() for c in w.columns})
    ann = trading_days_per_year(pd.DatetimeIndex(w.index))
    r = log_returns(w["close"])
    out = pd.DataFrame(
        {
            "close": w["close"],
            "ret_pct": r * 100,
            "rv21_cc_pct": rolling_vol(r, 21, ann),
            "rv21_parkinson_pct": parkinson_vol(w["high"], w["low"], 21, ann),
        }
    )
    # Ex-post realised vol over the NEXT 21 sessions: uses future data by construction and is
    # only for evaluating implied vol after the fact (never as a signal at t).
    out["rv21_fwd_cc_pct"] = out["rv21_cc_pct"].shift(-21)
    out["annualisation_days"] = ann
    return out


def build(
    store: MarketStore,
    settings: Settings,
    symbols: list[str] | None = None,
    keep_point_days: int = 30,
    full: bool = False,
) -> dict[str, pd.DataFrame]:
    """Incremental by default: trade dates already in the derived ``daily`` / ``expiry``
    tables are reused and only new dates are analysed (``full=True`` recomputes all)."""
    symbols = symbols or settings.options.underlyings
    o = settings.options
    flt = O.ChainFilter(
        min_premium=o.min_premium_points,
        min_volume=o.min_contracts_traded,
        min_days=o.min_days_to_expiry,
    )
    iv_bounds = (settings.validation.iv_min, settings.validation.iv_max)
    ext_path = external_curve_path(settings)
    ext = load_external_curve(ext_path) if ext_path else None
    rates = rate_lookup(store, o.fallback_discount_rate_pct, ext)
    dates = store.panel_dates("nse_fo_index")
    if not dates:
        raise InsufficientDataError("no nse_fo_index panel partitions; run ingestion first")
    sym_sql = ",".join(f"'{s}'" for s in symbols)
    panel = store.read_panel("nse_fo_index", where=f"symbol IN ({sym_sql})")
    panel["trade_date"] = pd.to_datetime(panel["trade_date"]).dt.date
    prev_daily = None if full else D.load(settings, PROJECT, "daily")
    prev_exp = None if full else D.load(settings, PROJECT, "expiry")
    prev_pts = None if full else D.load(settings, PROJECT, "points")
    done: set[tuple[date, str]] = set()
    if prev_daily is not None and prev_exp is not None and not prev_daily.empty:
        prev_daily["trade_date"] = pd.to_datetime(prev_daily["trade_date"]).dt.date
        prev_exp["trade_date"] = pd.to_datetime(prev_exp["trade_date"]).dt.date
        done = set(zip(prev_daily["trade_date"], prev_daily["symbol"], strict=True))
    daily, expiries, points = [], [], []
    keep_from = dates[-min(keep_point_days, len(dates))]
    for td, day in panel.groupby("trade_date"):
        if all((td, s_) in done for s_ in symbols):
            continue
        rate, src = rates(td)
        for sym in symbols:
            try:
                m, e, p = analyse_date(day, sym, td, flt, rate, src, iv_bounds)
            except InsufficientDataError as exc:
                log.warning("skip", trade_date=td, symbol=sym, reason=str(exc))
                continue
            daily.append(m)
            expiries.append(e)
            if td >= keep_from and not p.empty:
                points.append(p)
    base_cols = [
        c
        for c in (prev_daily.columns if prev_daily is not None else [])
        if not c.startswith(("rv21", "iv_minus", "india_vix"))
    ]
    frames = [pd.DataFrame(daily)]
    if done and prev_daily is not None:
        frames.insert(0, prev_daily[base_cols])
    daily_df = pd.concat(frames, ignore_index=True).sort_values(["symbol", "trade_date"])
    if done and prev_exp is not None:
        expiries.insert(0, prev_exp)
    if done and prev_pts is not None and not prev_pts.empty:
        prev_pts["trade_date"] = pd.to_datetime(prev_pts["trade_date"]).dt.date
        points.insert(0, prev_pts[prev_pts["trade_date"] >= keep_from])
    vix = store.wide(["NSE.IDX.INDIA_VIX.CLOSE"])
    if not vix.empty:
        vmap = {d.date(): v for d, v in vix["NSE.IDX.INDIA_VIX.CLOSE"].items()}
        daily_df["india_vix_close"] = [
            vmap.get(d) if s == "NIFTY" else np.nan
            for d, s in zip(daily_df["trade_date"], daily_df["symbol"], strict=True)
        ]
    rv_frames = []
    for sym in symbols:
        rv = realised_vol(store, sym)
        if not rv.empty:
            rv_frames.append(rv.assign(symbol=sym).reset_index(names="trade_date"))
    rv_all = pd.concat(rv_frames, ignore_index=True) if rv_frames else pd.DataFrame()
    if not rv_all.empty:
        rv_all["trade_date"] = pd.to_datetime(rv_all["trade_date"]).dt.date
        daily_df = daily_df.merge(
            rv_all[
                ["trade_date", "symbol", "rv21_cc_pct", "rv21_parkinson_pct", "rv21_fwd_cc_pct"]
            ],
            on=["trade_date", "symbol"],
            how="left",
        )
        daily_df["iv_minus_rv21_pct"] = daily_df["cm30_atm_vol_pct"] - daily_df["rv21_cc_pct"]
    out = {
        "daily": daily_df.reset_index(drop=True),
        "expiry": pd.concat(expiries, ignore_index=True) if expiries else pd.DataFrame(),
        "points": pd.concat(points, ignore_index=True) if points else pd.DataFrame(),
        "realised": rv_all,
    }
    out.update(risk_outputs(settings, panel, out["expiry"], out["daily"], out["realised"], symbols))
    info = {"first_date": str(dates[0]), "last_date": str(dates[-1]), "symbols": symbols}
    for name, df in out.items():
        D.save(settings, PROJECT, name, df, info)
    log.info("built", **{k: len(v) for k, v in out.items()})
    return out


def risk_history(daily: pd.DataFrame, realised: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Joint daily (index log return, change in 30-day ATM IV) for historical simulation."""
    d = daily[daily["symbol"] == symbol][["trade_date", "cm30_atm_vol_pct"]].copy()
    r = realised[realised["symbol"] == symbol][["trade_date", "ret_pct"]].copy()
    for f in (d, r):
        f["trade_date"] = pd.to_datetime(f["trade_date"]).dt.date
    h = d.merge(r, on="trade_date", how="inner").sort_values("trade_date")
    h["ret"] = h["ret_pct"] / 100
    h["d_iv"] = h["cm30_atm_vol_pct"].diff() / 100
    return h[["trade_date", "ret", "d_iv"]].assign(symbol=symbol)


def risk_outputs(
    settings: Settings,
    panel: pd.DataFrame,
    expiry: pd.DataFrame,
    daily: pd.DataFrame,
    realised: pd.DataFrame,
    symbols: list[str],
) -> dict[str, pd.DataFrame]:
    """Delta-hedged straddle backtest per symbol and the illustrative portfolio-risk report."""
    from nifty_vol_lab.analytics.backtest import CostAssumptions, run_backtest
    from nifty_vol_lab.analytics.portfolio_risk import (
        Position,
        greeks,
        historical_var,
        market_state,
        scenario_grid,
    )

    b = settings.backtest
    costs = CostAssumptions(b.option_half_spread_points, b.futures_cost_bp, b.stt_sell_option_pct)
    out: dict[str, pd.DataFrame] = {}
    bt_daily, bt_cycles, hist, risk_rows, scen = [], [], [], [], []
    panel = panel.copy()
    for c in ("trade_date", "expiry_date"):
        panel[c] = pd.to_datetime(panel[c]).dt.date
    exp = expiry.copy()
    exp["trade_date"] = pd.to_datetime(exp["trade_date"]).dt.date
    exp["expiry_date"] = pd.to_datetime(exp["expiry_date"]).dt.date
    for sym in symbols:
        try:
            dd, cyc = run_backtest(panel, exp, sym, side=b.side, costs=costs)
            bt_daily.append(dd)
            bt_cycles.append(cyc)
        except InsufficientDataError as exc:
            bt_cycles.append(pd.DataFrame([{"symbol": sym, "status": str(exc)}]))
        if realised is not None and not realised.empty:
            hist.append(risk_history(daily, realised, sym))
        # illustrative position: short one lot of the ATM straddle of the first monthly expiry
        last = max(exp.loc[exp["symbol"] == sym, "trade_date"])
        st = market_state(exp, sym, last)
        mon = st[st["is_monthly"] & (st["days"] >= 7)].sort_values("T")
        if mon.empty:
            continue
        e = mon.index[0]
        chain = panel[
            (panel["symbol"] == sym)
            & (panel["trade_date"] == last)
            & (panel["expiry_date"] == e)
            & (panel["instrument_type"] == "IDO")
        ]
        lot = float(chain["lot_size"].iloc[0])
        strikes = np.sort(chain["strike"].unique())
        k = float(strikes[np.argmin(np.abs(strikes - st.loc[e, "forward"]))])
        pos = [Position(e, "CE", k, -1), Position(e, "PE", k, -1)]
        g = greeks(pos, st, lot).assign(symbol=sym, trade_date=last)
        risk_rows.append(g)
        sc = scenario_grid(pos, st, lot)
        scen.append(sc.reset_index(names="spot_shock").assign(symbol=sym, trade_date=last))
        if hist:
            try:
                v = historical_var(pos, st, lot, hist[-1])
                risk_rows.append(
                    pd.DataFrame(
                        [
                            {
                                "symbol": sym,
                                "trade_date": last,
                                "kind": "HIST_VAR",
                                "value_inr": v["var_99_inr"],
                                "n_obs": v["n_obs"],
                                "var_95_inr": v["var_95_inr"],
                                "es_95_inr": v["es_95_inr"],
                                "var_99_inr": v["var_99_inr"],
                                "es_99_inr": v["es_99_inr"],
                            }
                        ]
                    )
                )
            except InsufficientDataError as exc:
                log.warning("var_skipped", symbol=sym, reason=str(exc))
    if bt_daily:
        out["backtest_daily"] = pd.concat(bt_daily, ignore_index=True)
    if bt_cycles:
        out["backtest_cycles"] = pd.concat(bt_cycles, ignore_index=True)
    if hist:
        out["risk_history"] = pd.concat(hist, ignore_index=True)
    if risk_rows:
        out["example_risk"] = pd.concat(risk_rows, ignore_index=True)
    if scen:
        out["example_scenarios"] = pd.concat(scen, ignore_index=True)
    return out
