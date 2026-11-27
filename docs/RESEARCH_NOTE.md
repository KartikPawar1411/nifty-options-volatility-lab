# NIFTY / BANKNIFTY implied volatility — research note (27 November 2026)

*Generated 27-Nov-2026 21:46 IST from NSE end-of-day bhavcopies. Measured results,
not forecasts.*

**Coverage.** 143 NSE sessions (04-May-2026 →
27-Nov-2026) for NIFTY and 143 for BANKNIFTY; 1,742 expiry
smiles fitted (median SVI RMSE 0.23 vol pts, 15 fits rejected above 3 vol
pts); realised vol from NSE index closes since Jan-2025.

## Today (27-Nov)

* NIFTY 25607.2; 30-day ATM implied vol 13.93%, our
  model-free 30-day vol 16.17% vs India VIX 16.55%.
* First monthly (29-Dec, 32 days): ATM
  13.71%, RR25 -0.55 vol, BF25
  +0.42 vol, implied carry 3.79% p.a.
  The RR25 is at the 91th percentile of its 143-session range
  (-3.50 to 0.67).
* Trailing 21-day realised vol 16.53% ⇒ IV − RV -2.60 vol pts.
* BANKNIFTY 30-day ATM 16.95%, first-monthly RR25 -0.74 vol.
* Put-call ratio (OI, all expiries): NIFTY 0.74, BANKNIFTY 0.91.

![smile](../reports/charts/nifty_smile.png)

![term](../reports/charts/nifty_term_structure.png)

## History

![vol](../reports/charts/nifty_vol_history.png)

* **Replication check.** Over 143 sessions our model-free 30-day vol differed from India
  VIX by -0.40 vol pts on average (mean absolute 0.47);
  level correlation 0.97, daily-change correlation 0.88. The gap comes from
  using closing prices of traded strikes instead of NSE's live mid quotes.
* **Implied vs subsequently realised** (ex-post, 122 sessions with 21 future sessions
  observed): 30-day ATM IV exceeded the next-21-session realised vol by +1.00
  vol pts on average (median +1.44); IV > RV on 63% of days.
  Overlapping windows and a single ~6-month regime make this descriptive, not a strategy result.

![skew](../reports/charts/nifty_skew_history.png)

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

## Delta-hedged short ATM straddle (one lot per monthly cycle)

| Symbol | Expiry | Entry IV % | Realised % | Option ₹ | Hedge ₹ | Costs ₹ | Net ₹ |
|---|---|---|---|---|---|---|---|
| NIFTY | 26-May-2026 | 17.5 | 14.1 | +35,289 | -24,589 | 313 | +10,387 |
| NIFTY | 30-Jun-2026 | 13.5 | 12.1 | +42,149 | -28,401 | 418 | +13,330 |
| NIFTY | 28-Jul-2026 | 12.7 | 12.3 | +35,558 | -26,771 | 403 | +8,384 |
| NIFTY | 25-Aug-2026 | 11.2 | 8.1 | +35,987 | -13,828 | 340 | +21,820 |
| NIFTY | 29-Sep-2026 | 9.0 | 9.7 | -78,081 | +74,953 | 260 | -3,388 |
| NIFTY | 27-Oct-2026 | 12.5 | 15.0 | +36,767 | -36,615 | 454 | -302 |
| NIFTY | 23-Nov-2026 | 15.4 | 15.9 | -117,335 | +105,338 | 274 | -12,270 |
| BANKNIFTY | 26-May-2026 | 20.1 | 20.2 | +61,878 | -55,516 | 392 | +5,970 |
| BANKNIFTY | 30-Jun-2026 | 16.7 | 16.0 | -3,287 | -1,256 | 364 | -4,907 |
| BANKNIFTY | 28-Jul-2026 | 14.6 | 16.0 | +8,715 | -11,784 | 427 | -3,497 |
| BANKNIFTY | 25-Aug-2026 | 13.3 | 9.1 | +45,927 | -10,745 | 290 | +34,892 |
| BANKNIFTY | 29-Sep-2026 | 10.3 | 12.7 | -74,453 | +75,661 | 285 | +924 |
| BANKNIFTY | 27-Oct-2026 | 14.3 | 11.5 | +20,333 | -11,444 | 379 | +8,510 |
| BANKNIFTY | 23-Nov-2026 | 15.7 | 22.7 | -185,119 | +162,902 | 294 | -22,512 |

Totals: BANKNIFTY: +19,380 ₹ over 7 cycles (4 positive); NIFTY: +37,962 ₹ over 7 cycles (4 positive). In 11 of 14 cycles the sign of the net P&L matches the sign of
entry IV minus realised volatility, as the gamma/theta trade-off predicts; the rest reflect
discrete daily hedging, the path of gamma near the strike and costs. Costs are configurable assumptions,
marks are closing prices (SVI where a leg did not trade at the close), few cycles: descriptive.

## Risk of an illustrative short ATM straddle (1 lot, first monthly)

* BANKNIFTY: delta -176 ₹/1%, gamma -1,502 ₹/(1%)², vega -4,461 ₹/vol pt, theta +1,169 ₹/day; 1-day historical VaR 99% ₹18,135, ES 99% ₹20,136 (142 joint moves)
* NIFTY: delta -172 ₹/1%, gamma -1,633 ₹/(1%)², vega -3,925 ₹/vol pt, theta +832 ₹/day; 1-day historical VaR 99% ₹11,889, ES 99% ₹14,074 (142 joint moves)

Illustrative position, not a recommendation; mid prices, parallel smile shifts.
