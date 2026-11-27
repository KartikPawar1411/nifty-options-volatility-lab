# Options Lab — Interview guide

## 60-second explanation

"I built an implied-volatility surface for NIFTY and BANKNIFTY from NSE's end-of-day F&O
bhavcopy, about 140 sessions. For each expiry I back the forward out of put-call parity
using the near-the-money strikes, so I never assume a dividend yield. I compute Black-76
implied vols on OTM traded options with a C++ pricing core exposed to Python through
pybind11, and fit an SVI smile per expiry. From that I get ATM vol, 25-delta risk reversals
and butterflies, a 30-day constant-maturity ATM vol, and a model-free variance replication
that I check against India VIX: same methodology, but closing prices instead of live
quotes. I then compare implied with subsequently realised vol. Everything is reproducible
from the raw exchange files, which are stored immutably with hashes."

## Concepts it tests

* Put-call parity, forwards vs spot, why index options are priced on the forward (Black-76)
* Implied vol inversion, no-arbitrage bounds, vega and why OTM quotes are used
* Smile/skew: why equity-index puts are richer (crash risk, demand for protection, leverage effect)
* Risk reversal and butterfly as the market's skew and convexity quotes
* Variance swaps and the VIX formula; why model-free vol > ATM vol under a convex smile
* Total-variance interpolation; calendar and butterfly arbitrage
* Variance risk premium and why short-vol strategies have negative skew

## Derivations to know

**Black-76.** Under the T-forward measure F is a martingale, F_T = F·exp(σW_T − σ²T/2), so
C = DF·E[(F_T − K)⁺] = DF[F N(d1) − K N(d2)].

**Parity → forward.** C − P = DF·E[F_T − K] = DF(F − K) ⇒ F = K + (C − P)/DF.

**Why not estimate DF from parity?** slope(C − P on K) = −DF. With closing-price noise σ_ε ≈ 15
points over n ≈ 50 strikes with std(K) ≈ 750, se(slope) ≈ σ_ε/(√n·std K) ≈ 0.003, i.e. a rate
error ≈ 0.003/T ≈ 9 % p.a. for a 12-day option. But ∂IV/∂DF is tiny: IV error ≈ ε·C/vega
(≈ 0.015 vol pts for 1.2 % rate error at 30d ATM). So take F from parity, DF from a market rate.

**Model-free variance.** For any twice-differentiable payoff, f(S_T) = f(F) + f′(F)(S_T − F) +
∫₀^F f″(K)(K − S_T)⁺dK + ∫_F^∞ f″(K)(S_T − K)⁺dK. With f = −2 ln: E[σ²T] = 2∫ Q(K)/K² dK·e^{rT}
⇒ the discretised CBOE sum.

**25-delta strike.** Call delta (undiscounted) N(d1) = 0.25 ⇒ d1 = −0.674 ⇒
k = 0.674 σ√T + σ²T/2 (solved numerically because σ depends on k).

## Likely questions

1. *Why OTM options only?* ITM options have more intrinsic value and less vega relative to
   their price, and trade thinly, so their IVs are noisier. By parity they carry the same
   information as OTM.
2. *How did you check your IVs are right?* Three independent checks: C++ vs NumPy reference
   (1e-9), an IV round trip, and the VIX replica against NSE's published India VIX.
3. *What is SVI and why that parameterisation?* Five parameters, linear wings consistent with
   Roger Lee's moment formula, a fast quasi-explicit calibration. Mention that raw SVI can still
   admit butterfly arbitrage, and that I count static-arbitrage violations separately.
4. *Why does your VIX differ from India VIX?* Closing prices are not synchronous mid quotes,
   I use only traded strikes, and NSE applies its own strike-truncation and interpolation rules.
5. *What does a negative RR25 mean economically?* Puts are bid relative to calls: demand for
   downside protection and negative spot-vol correlation.

## Harder follow-ups

* *Your IV − RV is positive most days. Is selling vol free money?* No. The VRP compensates for
  crash risk. P&L depends on path and hedging frequency (gamma P&L ≈ ½Γ S² (σ_r² − σ_i²) dt),
  costs (STT, spreads, margin), and the sample is one regime with overlapping windows.
* *How would you handle the weekend and holidays?* Use business-day or variance-time clocks
  (e.g. weight non-trading days at about 0.2), which matters a lot for weekly options.
* *What would you change for intraday use?* Live bid/ask mid quotes, a spread-weighted fit,
  SSVI or arbitrage-free surface interpolation, and a dividend/rate curve cross-checked
  against futures.
* *How do you know the forward isn't biased by stale strikes?* Median of nearest-the-money
  parity forwards; dispersion reported (`forward_mad`, typically < 3 points for liquid expiries);
  futures as a cross-check for monthly expiries.

## Limitations and improvements

* EOD data only, no bid/ask. Wings and long expiries are indicative.
* Next: SSVI / eSSVI for calendar-arbitrage-free surfaces; local-vol or Heston calibration;
  delta-hedged short-straddle P&L simulation with costs; intraday snapshots; stock options.

## New modules — likely questions

* *Walk me through the hedged straddle P&L.* Daily hedged P&L ≈ ½Γ S²(σ_realised² − σ_implied²)dt:
  short gamma earns theta while realised < implied and pays it back in big moves. In the data,
  September and November cycles lost as realised vol caught up with implied.
* *Why is the hedge P&L so large?* It offsets the option's delta P&L; what remains is the gamma /
  theta trade-off plus costs.
* *How do you compute VaR for options?* Full revaluation under historical joint moves of spot
  and implied vol, not delta-normal — options are non-linear.
