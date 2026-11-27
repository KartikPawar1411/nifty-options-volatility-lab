# Options Lab — Data dictionary

## Inputs

| Variable | Source field | Unit | Frequency | Transformation |
|---|---|---|---|---|
| `trade_date` | `TradDt` (NSE F&O UDiFF) | date (IST) | daily, NSE sessions | parsed `YYYY-MM-DD`; must equal the requested file date |
| `expiry_date` | `FininstrmActlXpryDt` | date | per contract | actual (holiday-adjusted) expiry |
| `strike` | `StrkPric` | index points | per contract | numeric |
| `option_type` | `OptnTp` | CE / PE | per contract | — |
| `price` | `SttlmPric` | index points | daily | used only when volume ≥ 1 and `SttlmPric == ClsPric` (else exchange-theoretical) |
| `underlying_price` | `UndrlygPric` | index points | daily | spot used only for strike filtering and carry |
| `volume_contracts` | `TtlTradgVol` | contracts | daily | filter ≥ 1 |
| `oi_units` | `OpnIntrst` | units (contracts × lot) | daily | `oi_contracts = oi_units / lot_size` |
| `lot_size` | `NewBrdLotQty` | units per contract | daily | — |
| `futures_price` | `SttlmPric` of `IDF` row | index points | daily | forward fallback (traded futures only) |
| India VIX | `NSE.IDX.INDIA_VIX.CLOSE` (ind_close_all) | % p.a. | daily | comparison only |
| Index OHLC | `NSE.IDX.NIFTY_50.*`, `NSE.IDX.NIFTY_BANK.*` | index points | daily | realised vol |
| INR rate for DF | `CCIL.MM.TREP.WAVG` → `RBI.MMO.TREPS.WAVG` → `CCIL.YTM.TBILL.91D` → `RBI.POLICY.REPO` | % p.a. | daily snapshots | as-of lookup; source recorded |

## Output `daily` (one row per trade date × symbol)

| Column | Unit | Definition |
|---|---|---|
| `spot` | index points | `UndrlygPric` |
| `rate_pct`, `rate_source` | %, text | INR rate used for DF and where it came from |
| `n_points` | count | valid OTM IV points |
| `cm30_atm_vol_pct`, `cm30_note` | % p.a., text | 30-day ATM vol (total-variance interpolation) and method note |
| `vix_style_30d_pct` | % p.a. | model-free 30-day vol (CBOE method, closing prices) |
| `india_vix_close` | % p.a. | NSE India VIX close (NIFTY only) |
| `near_*` | | nearest expiry ≥ 2 days: expiry, days, ATM, RR25, BF25, carry, arbitrage-violation count |
| `m1_*` | | first *monthly* expiry (has a listed future) ≥ 7 days: same fields + `m1_max_pain` |
| `pcr_oi_all`, `pcr_volume_all` | ratio | put/call open interest and volume, all expiries |
| `rv21_cc_pct` | % p.a. | trailing 21-session close-to-close realised vol |
| `rv21_parkinson_pct` | % p.a. | trailing 21-session Parkinson vol |
| `rv21_fwd_cc_pct` | % p.a. | realised vol over the **next** 21 sessions (ex-post evaluation only) |
| `iv_minus_rv21_pct` | vol pts | `cm30_atm_vol_pct − rv21_cc_pct` |

## Output `expiry` (trade date × symbol × expiry)

| Column | Unit | Definition |
|---|---|---|
| `T`, `days` | years, days | ACT/365 time to expiry (15:30 IST → 15:30 IST) |
| `forward`, `method` | index pts, text | parity median forward, or `futures_settlement` |
| `df` | — | `exp(−rate·T)` |
| `n_pairs`, `forward_mad` | count, index pts | parity pairs used; median absolute deviation of per-strike forwards |
| `box_rate_pct` | % p.a. | −ln(slope of C−P on K)/T — diagnostic only |
| `carry_pct_pa` | % p.a. | (F/S − 1)/T |
| `is_monthly` | bool | expiry has a listed index future |
| `svi_a, svi_b, svi_rho, svi_m, svi_sigma` | — | raw-SVI parameters (total variance) |
| `svi_rmse_volpts` | vol pts | fit RMSE |
| `svi_error` | text | reason an expiry was not fitted / fit rejected |
| `atm_vol_pct`, `call25_vol_pct`, `put25_vol_pct` | % p.a. | from the SVI smile |
| `rr25_pct`, `bf25_pct` | vol pts | risk reversal, butterfly |
| `k_call25`, `k_put25` | ln(K/F) | 25Δ log-moneyness |
| `atm_skew_dvol_dk` | vol (decimal) per unit k | slope of the smile at the money |
| `mf_variance`, `mf_strikes` | variance (decimal), count | model-free variance and strikes used |
| `arb_call_monotonic`, `arb_call_convexity`, `arb_put_monotonic`, `arb_put_convexity` | count | static-arbitrage violations > 1 tick in closing prices |

## Output `points` (latest 30 sessions)

One row per OTM quote: `strike`, `option_type`, `price`, `forward`, `df`, `log_moneyness`,
`iv` (decimal), `delta_fwd` (undiscounted), `vega` (index points per 1.00 vol),
`volume_contracts`, `oi_contracts`, `iv_valid`.

## Backtest and risk outputs

| Dataset | Column | Unit | Definition |
|---|---|---|---|
| `backtest_cycles` | expiry, entry, side, strike, lot_size, sessions | | one row per monthly cycle |
| | entry_premium_pts, entry_iv_pct, realised_vol_pct | pts, % | at entry; realised over the cycle |
| | option_pnl_inr, hedge_pnl_inr, cost_inr, net_pnl_inr | ₹ per lot | P&L decomposition |
| | model_marked_days | count | sessions where a leg was marked from the SVI smile |
| `backtest_daily` | call, put, iv_call, iv_put, hedge_units, option_pnl, hedge_pnl, cost, net_pnl, flags | pts, ₹ | daily path |
| `risk_history` | ret, d_iv | decimal | joint daily index log return and ATM IV change |
| `example_risk` | value_inr, delta_inr_per_1pct, gamma_inr_per_1pct2, vega_inr_per_volpt, theta_inr_per_day, var/es | ₹ | illustrative short ATM straddle (not a recommendation) |
| `example_scenarios` | shock × vol-shift grid | ₹ | full-revaluation P&L |
