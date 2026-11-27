# Options Lab — Methodology

## 1. What is calculated

For every NSE trading session in the loaded window and for NIFTY and BANKNIFTY:

| Output | Definition |
|---|---|
| Forward `F(T)` per expiry | Put-call-parity forward from traded near-the-money strikes |
| Implied vol per quote | Black-76 implied volatility of each OTM, traded option |
| SVI smile per expiry | Raw-SVI fit of total implied variance in log-moneyness |
| ATM-forward vol, RR25, BF25 | Read off the fitted smile |
| 30-day ATM vol | Total-variance interpolation of ATM vol across expiries |
| 30-day model-free vol | CBOE / India-VIX variance replication from OTM closing prices |
| Realised vol | 21-session close-to-close and Parkinson (high-low) |
| Positioning | Put-call ratios (OI, volume), open interest by strike, max pain |
| Diagnostics | Static-arbitrage violations, parity-forward dispersion, box-spread rate |

**Why it matters.** The implied-vol surface is the price list of an options desk: its level
(ATM), skew (RR25) and convexity (BF25) are what market makers quote and risk-manage, and the
gap between implied and realised volatility is the variance risk premium that option sellers
earn and buyers pay.

## 2. Data

NSE F&O UDiFF bhavcopy (`BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip`), index options
(`FinInstrmTp = IDO`) and index futures (`IDF`). Verified unit facts:

* `TtlTradgVol` is in **contracts**; `OpnIntrst` is in **units** (contracts × lot size). OI in
  contracts = `OpnIntrst / NewBrdLotQty`.
* `TtlTrfVal` is notional turnover: (strike + premium) × quantity.
* `SttlmPric` is *not* always a market price. For contracts with zero volume it is an
  exchange-computed theoretical price. More subtly, for options that traded during the day
  but **not in the closing window**, NSE also publishes a theoretical settlement (different
  from `ClsPric`). On 26-Nov-2026 this applied to 580 of 2,190 traded index-option rows (27 %).
  Before this was caught, those rows produced a flat ~14 % IV band beneath the 22-Dec smile.
  **Rule: a quote is used only if volume ≥ 1 and `SttlmPric == ClsPric`.** The count is
  recorded by the validation check `traded_option_theoretical_settlement`.

## 3. Forward and discount factor

Put-call parity for European options on the same expiry:

```
C(K) − P(K) = DF · (F − K)
```

For each expiry, take the (up to) six strikes where both the call and the put traded and
|C − P| is smallest (i.e. nearest the forward), compute `F_i = K_i + (C_i − P_i)/DF` and use the
median. Median and nearest-the-money selection make the estimate robust to the stale closing
prices of individual strikes. Fallback, when fewer than three parity pairs exist: the traded
futures settlement price for that expiry (monthly expiries only).

**The discount factor is not estimated from parity.** In principle the slope of `C − P` on `K`
is `−DF`. In practice NSE closing prices are independent 30-minute VWAPs, carrying 10–15 index
points of noise; over a ±5 % strike range the slope's standard error implies rate errors of
several percent p.a. for weekly expiries (the box-implied rates came out between 2 % and 57 % on
26-Nov-2026). Implied vol is nearly insensitive to DF — a 100 bp rate error moves a 30-day ATM
NIFTY vol by less than 0.02 vol points (price error ≈ ε·C, IV error ≈ ε·C/vega) — but very
sensitive to `F`. So `F` comes from parity and `DF = exp(−r·T)` uses an observed INR
rate. If an external risk-free curve is configured (`[rates] external_curve_path` or
`NIFTYVOL_RISK_FREE_CURVE`; the file exported by `indian-gsec-rates-monitor`), its
continuously compounded 3-month zero rate on the latest curve date on/before the trade date is
used. Otherwise this repository's own data is used, in priority order: CCIL TREPS weighted average, RBI MMO TREPS, CCIL 91-day
T-Bill, RBI policy repo. The rate and its source are stored for every date. For dates earlier
than the first rate observation in the store, the earliest observation is used and labelled
"backfilled". The parity slope is still reported as `box_rate_pct` — a diagnostic only.

## 4. Implied volatility (C++ core)

Black-76 on the forward (no dividend assumption required):

```
C = DF [F N(d1) − K N(d2)],   P = DF [K N(−d2) − F N(−d1)]
d1 = [ln(F/K) + σ²T/2] / (σ√T),   d2 = d1 − σ√T
T = ACT/365 from 15:30 IST on the trade date to 15:30 IST on expiry
```

`nvlcore::black76_implied_vol` solves for σ with Newton–Raphson safeguarded by a bisection
bracket on [1e-6, 10], starting from the Brenner–Subrahmanyam approximation. Prices outside the
no-arbitrage bounds `DF·max(F−K,0) ≤ C < DF·F` return NaN rather than a forced number. The C++
kernels are validated against an independently written NumPy/SciPy implementation (agreement
≤ 1e-9 on 400 random contracts), Hull's textbook example, put-call parity, finite-difference
Greeks and an implied-vol round trip (394 C++ checks under CTest plus the pytest suite).

Quote selection: OTM only (calls with K ≥ F, puts with K < F — the liquid side), traded volume
≥ 1 contract, premium ≥ 0.5 index points (below that the ₹0.05 tick dominates), at least
2 calendar days to expiry, and 1 % < IV < 300 %.

## 5. SVI smile

Raw SVI (Gatheral 2004) for total variance `w(k) = σ_imp(k)² T` in log-moneyness `k = ln(K/F)`:

```
w(k) = a + b [ ρ (k − m) + √((k − m)² + σ²) ]
```

Calibrated with the quasi-explicit method of Zeliade (2009): for fixed `(m, σ)` the model is
linear in `(a, d = ρbσ, c = bσ)` after the change of variable `y = (k−m)/σ`, so an exact bounded
linear least-squares solve (`0 ≤ c ≤ 4σ`, `|d| ≤ c`, minimum variance ≥ 0) sits inside a
two-parameter outer search over `(m, σ)` with three starting points. Weights are √vega. Fits
with RMSE above 3 vol points are rejected and the expiry's smile metrics are left empty.

From the fitted smile:

* **ATM vol** = σ at k = 0 (at-the-money-forward).
* **25-delta strikes**: undiscounted forward delta, call `N(d1) = 0.25`, put `N(d1) − 1 = −0.25`,
  solved by root-finding on the fitted smile.
* **RR25** = σ(25Δ call) − σ(25Δ put). Negative means OTM puts are richer (equity-index skew).
* **BF25** = ½[σ(25Δ call) + σ(25Δ put)] − σ(ATM): smile curvature / tail premium.

## 6. 30-day measures

* **30-day ATM vol**: linear interpolation of ATM total variance `σ²T` in T between the
  bracketing expiries, `σ30 = √(w(T30)/T30)`. Interpolating variance (not vol) is consistent with
  variance additivity across time.
* **30-day model-free vol** (VIX methodology, CBOE white paper, also used by NSE for India VIX):

```
σ²(T) = (2/T) Σ (ΔK_i / K_i²) e^{rT} Q(K_i) − (1/T) (F/K₀ − 1)²
```

with `K₀` the first strike at or below `F`, `Q` the OTM option price (average of call and put at
`K₀`), and interpolation to 30 days between the two expiries bracketing 30 days. This
replicates a variance swap rate. It exceeds ATM vol when the smile is convex.

**Validation against the official index.** India VIX is published by NSE from live order-book
mid quotes during the session; our replica uses closing prices of traded strikes only and no
zero-bid truncation rule. The dashboard reports the mean and mean-absolute difference and the
correlation of daily changes between the replica and India VIX over the loaded window — an
end-to-end check on the data pipeline, the forwards and the strike filtering.

## 7. Realised volatility

From NSE `ind_close_all` (Nifty 50 / Nifty Bank OHLC):

* close-to-close: `σ = √A · std(ln Cₜ/Cₜ₋₁)` over 21 sessions;
* Parkinson: `σ² = A · mean(ln(H/L)²) / (4 ln 2)`;

where `A` is the **observed** number of trading sessions per year in the sample (NSE ≈ 248), not
an assumed 252. `rv21_fwd` is the realised vol over the *next* 21 sessions. It uses future data
by construction and is only used to evaluate implied vol after the fact, never as a signal.

## 8. Positioning statistics

* PCR(OI) = put OI / call OI in contracts; PCR(volume) analogous.
* Max pain = strike minimising Σ call OI·max(S−K,0) + Σ put OI·max(K−S,0). Descriptive only —
  there is no reliable evidence that settlement gravitates to it.

## 9. Static-arbitrage diagnostics

For each expiry, closing call prices should be non-increasing and convex in K, puts
non-decreasing and convex. Violations larger than one tick are counted. With non-synchronous
closes and no bid/ask these are data-quality signals, not executable arbitrage: crossing a
spread, paying STT and margining a butterfly would absorb them.

## 10. Assumptions and weaknesses

| Assumption | Consequence / where it fails |
|---|---|
| Closing prices represent a coherent cross-section | Strikes' closing VWAPs are not simultaneous; noise is largest in illiquid wings and long expiries |
| European exercise, Black-76 | Correct for NSE index options; Black-76 is a quoting convention, the smile carries the model error |
| No bid/ask in the data | IVs are mid-ish; true tradable IV ranges are wider, especially in the wings |
| DF from an overnight INR rate | Negligible IV impact (§3); term-structure of rates ignored |
| SVI with box constraints | Not guaranteed free of butterfly arbitrage for every parameter set; very short expiries (≤ 2 days) excluded |
| ACT/365 calendar time | Ignores weekend/holiday variance seasonality; weekly options span few trading days, so per-day vol on expiry week is understated or overstated |
| VRP evaluation over ~6 months | One regime; overlapping 21-day windows → strongly autocorrelated; not a backtest of a tradable strategy (no costs, no hedging error) |

**When it can fail.** Event days (budget, RBI policy, elections) produce discontinuous jumps that
diffusive models and calendar-time interpolation handle poorly. On days of extreme moves
closing prices of different strikes reflect different underlying levels. New contract listings
with few traded strikes give unstable smiles.

**How a professional should read it.** ATM level and RR/BF are reliable for the liquid weekly
and first monthly expiries; treat far expiries and deep wings as indicative. IV − RV is a
descriptive spread, not a forecast of option-selling P&L, which depends on path, hedging
frequency and costs.

## 11. Delta-hedged straddle backtest

One cycle per monthly expiry E: enter at the close of the first session after the previous
monthly expiry, sell (default) or buy one lot of the call and put at the strike nearest E's
parity forward, delta-hedge at every close with E's future, settle the options at intrinsic
value against the index close on E.

```
option P&L_t = side · lot · Σ (V_t − V_{t−1})
hedge P&L_t  = h_{t−1} · (Fut_t − Fut_{t−1}),   h_t = −side · lot · Σ Δ_leg(t)   (Black-76)
```

Marks: the published close when the leg traded in the closing window, else the same day's SVI
model price (counted as `model_marked_days`). Costs are **assumptions** in `[backtest]`
(option half-spread at entry, futures cost in bp of notional per unit re-hedged, STT on premium
sold) — set them to actual charges. Validation (unit tests, synthetic Black-76 world): a
hedged short straddle earns theta when realised ≪ implied, loses when realised ≫ implied, and
has small P&L relative to premium when realised = implied.

Limitations: ~7 monthly cycles in the loaded data, one regime, daily (not continuous) hedging,
no bid/ask on marks, no margin financing. Descriptive, not evidence of an edge.

## 12. Portfolio risk

Positions (expiry, CE/PE/FUT, strike, signed lots) are valued with the C++ Black-76 kernels on
the day's forwards, discount factors and SVI smiles.

* Greeks in ₹: delta per 1 % forward move (Δ·F·1 %·units), gamma per (1 % move)²
  (½Γ(F·1 %)²·units), vega per vol point, theta per day.
* Scenario grid: full revaluation for forward shocks × parallel vol shifts (sticky strike).
* Historical simulation: each loaded session's joint (index log return, change in 30-day ATM
  IV) applied to today's portfolio with one day of decay → 1-day VaR / ES at 95 % and 99 %
  (minimum 60 joint observations).

Limitations: parallel smile shifts (no skew dynamics), ~140-session window, mid prices.
