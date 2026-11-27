"""Delta-hedged ATM straddle backtest on NSE end-of-day data.

Strategy (one cycle per monthly expiry E):

1. **Entry** at the close of the first session after the previous monthly expiry (or the first
   session in the data): sell (``side=-1``) or buy (``side=+1``) one lot of the call and the
   put at the listed strike nearest the parity forward of E.
2. **Daily delta hedge** at each close with E's index future: hold −(portfolio delta) units,
   computed with Black-76 from that day's implied vol of each leg. Decisions use only that
   day's close; the hedge earns the next day's futures change.
3. **Marks**: the published closing price when the leg traded and ``SttlmPric == ClsPric``;
   otherwise the price implied by that day's fitted SVI smile (flagged ``model_mark``). If no
   smile exists that day the last mark's implied vol is reused (flagged ``iv_carried``).
4. **Expiry**: options settle at intrinsic value against the index close on E (cash-settled
   European options); the future converges to the same close.

P&L per day (index points × lot size = ₹):
    option P&L  = side · lot · Σ_legs (V_t − V_{t−1})
    hedge P&L   = h_{t−1} · (Fut_t − Fut_{t−1}),   h = −side · lot · Σ_legs Δ_leg

Costs are **assumptions**, configurable in ``[backtest]``: a half-spread per option unit at
entry, a cost in bp of notional per futures unit traded at each rebalance, and STT on the
premium of options sold. They are not market observations and are reported separately.

Limitations: one strategy, a handful of monthly cycles, daily (not intraday) hedging, closing
prices without bid/ask, no margin financing, model marks when a leg did not trade at the close.
Descriptive, not evidence of a persistent edge.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from nifty_vol_lab import pricing
from nifty_vol_lab.analytics.options import SVIParams
from nifty_vol_lab.calendars import option_time_to_expiry
from nifty_vol_lab.errors import InsufficientDataError


@dataclass(frozen=True)
class CostAssumptions:
    option_half_spread_points: float = 0.5  # index points per option unit, at entry
    futures_cost_bp: float = 0.5  # bp of notional per futures unit traded
    stt_sell_option_pct: float = 0.1  # % of premium on options sold (assumption)


def _svi_vol(exp_row: pd.Series, strike: float) -> float:
    p = SVIParams(
        exp_row["svi_a"],
        exp_row["svi_b"],
        exp_row["svi_rho"],
        exp_row["svi_m"],
        exp_row["svi_sigma"],
    )
    return float(p.vol(np.log(strike / exp_row["forward"]), exp_row["T"]))


def run_cycle(
    panel: pd.DataFrame,
    expiry_table: pd.DataFrame,
    symbol: str,
    expiry: date,
    entry: date,
    side: int = -1,
    costs: CostAssumptions | None = None,
) -> tuple[pd.DataFrame, dict[str, object]]:
    """Simulate one cycle. Returns (daily P&L frame, cycle summary)."""
    costs = costs or CostAssumptions()
    sp = panel[(panel["symbol"] == symbol)]
    days = sorted(d for d in sp["trade_date"].unique() if entry <= d <= expiry)
    if len(days) < 3 or days[-1] != expiry:
        raise InsufficientDataError(f"{symbol} {expiry}: cycle not fully covered by the data")
    ex = expiry_table[
        (expiry_table["symbol"] == symbol) & (expiry_table["expiry_date"] == expiry)
    ].set_index("trade_date")
    if entry not in ex.index:
        raise InsufficientDataError(f"{symbol} {expiry}: no forward on entry date {entry}")
    F0 = float(ex.loc[entry, "forward"])
    opts0 = sp[
        (sp["trade_date"] == entry)
        & (sp["instrument_type"] == "IDO")
        & (sp["expiry_date"] == expiry)
    ]
    if opts0.empty:
        raise InsufficientDataError(f"{symbol} {expiry}: no options listed on entry {entry}")
    strikes = np.sort(opts0["strike"].unique())
    K = float(strikes[np.argmin(np.abs(strikes - F0))])
    lot = float(opts0["lot_size"].iloc[0])
    rows: list[dict[str, object]] = []
    prev_vals: dict[str, float] = {}
    prev_iv: dict[str, float] = {}
    prev_fut = np.nan
    hedge = 0.0
    for d in days:
        day = sp[sp["trade_date"] == d]
        fut = day[(day["instrument_type"] == "IDF") & (day["expiry_date"] == expiry)]
        fut_px = float(fut["settlement_price"].iloc[0]) if not fut.empty else np.nan
        und = float(day["underlying_price"].dropna().iloc[0])
        is_expiry = d == expiry
        vals, deltas, flags = {}, {}, []
        T = option_time_to_expiry(d, expiry)
        er = ex.loc[d] if d in ex.index else None
        for cp, typ in ((1, "CE"), (-1, "PE")):
            if is_expiry:
                vals[typ] = max(cp * (und - K), 0.0)
                deltas[typ] = 0.0
                continue
            leg = day[
                (day["instrument_type"] == "IDO")
                & (day["expiry_date"] == expiry)
                & (day["strike"] == K)
                & (day["option_type"] == typ)
            ]
            F = float(er["forward"]) if er is not None else (fut_px if np.isfinite(fut_px) else und)
            df_ = float(er["df"]) if er is not None else 1.0
            market = (
                not leg.empty
                and leg["volume_contracts"].iloc[0] >= 1
                and abs(leg["settlement_price"].iloc[0] - leg["close"].iloc[0]) < 0.005
            )
            if market:
                px = float(leg["settlement_price"].iloc[0])
                iv = float(np.asarray(pricing.black76_implied_vol(px, F, K, T, df_, cp)))
                if not np.isfinite(iv):
                    iv = prev_iv.get(typ, np.nan)
                    flags.append(f"{typ}:iv_unsolved")
            elif er is not None and pd.notna(er.get("svi_a")):
                iv = _svi_vol(er, K)
                px = float(np.asarray(pricing.black76_price(F, K, T, iv, df_, cp)))
                flags.append(f"{typ}:model_mark")
            else:
                iv = prev_iv.get(typ, np.nan)
                px = float(np.asarray(pricing.black76_price(F, K, T, iv, df_, cp)))
                flags.append(f"{typ}:iv_carried")
            vals[typ], prev_iv[typ] = px, iv
            deltas[typ] = float(np.asarray(pricing.black76_delta(F, K, T, iv, df_, cp)))
        opt_pnl = side * lot * sum(vals[k] - prev_vals[k] for k in vals) if prev_vals else 0.0
        hedge_pnl = hedge * (fut_px - prev_fut) if np.isfinite(prev_fut) else 0.0
        new_hedge = 0.0 if is_expiry else -side * lot * (deltas["CE"] + deltas["PE"])
        traded_units = abs(new_hedge - hedge)
        fut_cost = (
            traded_units * (fut_px if np.isfinite(fut_px) else und) * costs.futures_cost_bp / 1e4
        )
        opt_cost = 0.0
        if not prev_vals:  # entry
            opt_cost = 2 * lot * costs.option_half_spread_points
            if side < 0:
                opt_cost += lot * (vals["CE"] + vals["PE"]) * costs.stt_sell_option_pct / 100
        rows.append(
            {
                "trade_date": d,
                "underlying": und,
                "futures": fut_px,
                "strike": K,
                "call": vals["CE"],
                "put": vals["PE"],
                "iv_call": prev_iv.get("CE"),
                "iv_put": prev_iv.get("PE"),
                "hedge_units": new_hedge,
                "option_pnl": opt_pnl,
                "hedge_pnl": hedge_pnl,
                "cost": fut_cost + opt_cost,
                "flags": ";".join(flags),
            }
        )
        prev_vals, prev_fut, hedge = vals, fut_px, new_hedge
    daily = pd.DataFrame(rows)
    daily["net_pnl"] = daily["option_pnl"] + daily["hedge_pnl"] - daily["cost"]
    daily["cum_net_pnl"] = daily["net_pnl"].cumsum()
    r = np.log(daily["underlying"] / daily["underlying"].shift(1)).dropna()
    T0 = option_time_to_expiry(entry, expiry)
    rv = float(r.std(ddof=1) * np.sqrt(len(r) / T0)) * 100 if len(r) > 2 and T0 > 0 else np.nan
    summary = {
        "symbol": symbol,
        "expiry": expiry,
        "entry": entry,
        "side": side,
        "strike": K,
        "lot_size": lot,
        "sessions": len(days),
        "entry_premium_pts": float(daily[["call", "put"]].iloc[0].sum()),
        "entry_iv_pct": float(
            np.nanmean([daily["iv_call"].iloc[0], daily["iv_put"].iloc[0]]) * 100
        ),
        "realised_vol_pct": rv,
        "option_pnl_inr": float(daily["option_pnl"].sum()),
        "hedge_pnl_inr": float(daily["hedge_pnl"].sum()),
        "cost_inr": float(daily["cost"].sum()),
        "net_pnl_inr": float(daily["net_pnl"].sum()),
        "model_marked_days": int(daily["flags"].str.contains("model_mark|iv_carried").sum()),
    }
    return daily.assign(symbol=symbol, expiry=expiry), summary


def run_backtest(
    panel: pd.DataFrame,
    expiry_table: pd.DataFrame,
    symbol: str,
    side: int = -1,
    costs: CostAssumptions | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All complete monthly cycles in the data. Returns (daily, per-cycle summary)."""
    panel = panel.copy()
    for c in ("trade_date", "expiry_date"):
        panel[c] = pd.to_datetime(panel[c]).dt.date
    ex = expiry_table[(expiry_table["symbol"] == symbol) & expiry_table["is_monthly"]]
    dates = sorted(panel.loc[panel["symbol"] == symbol, "trade_date"].unique())
    monthly = sorted(e for e in ex["expiry_date"].unique() if dates and dates[0] < e <= dates[-1])
    dailies, summaries = [], []
    prev_exp = None
    for e in monthly:
        start = next((d for d in dates if (prev_exp is None or d > prev_exp)), None)
        prev_exp = e
        if start is None:
            continue
        try:
            daily, summ = run_cycle(panel, expiry_table, symbol, e, start, side, costs)
        except InsufficientDataError as exc:
            summaries.append({"symbol": symbol, "expiry": e, "status": str(exc)})
            continue
        dailies.append(daily)
        summaries.append(summ)
    if not dailies:
        raise InsufficientDataError(f"no complete monthly cycle for {symbol}")
    return pd.concat(dailies, ignore_index=True), pd.DataFrame(summaries)
