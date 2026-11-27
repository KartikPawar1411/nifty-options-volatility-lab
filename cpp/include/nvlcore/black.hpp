// nvlcore — Black-76 / Black-Scholes pricing core.
//
// Conventions
//   F      forward price of the underlying for the option's expiry (index points)
//   K      strike (index points)
//   T      time to expiry in years (ACT/365)
//   sigma  annualised lognormal volatility (decimal, 0.15 = 15%)
//   df     discount factor to the premium settlement date, df = exp(-r T)
//   is_call  +1 for a call, -1 for a put (any non-positive value is treated as a put)
//
// Black-76 prices a European option on a forward:
//   C = df [F N(d1) - K N(d2)],   P = df [K N(-d2) - F N(-d1)]
//   d1 = [ln(F/K) + sigma^2 T / 2] / (sigma sqrt(T)),   d2 = d1 - sigma sqrt(T)
// Pricing on the forward avoids having to assume a dividend yield for an equity index:
// the forward is backed out of put-call parity on the same expiry.
#pragma once

#include <limits>

namespace nvlcore {

constexpr double kNaN = std::numeric_limits<double>::quiet_NaN();

double norm_pdf(double x) noexcept;
double norm_cdf(double x) noexcept;

// ---- Black-76 on a forward -------------------------------------------------------------
double black76_price(double F, double K, double T, double sigma, double df, int is_call) noexcept;

// Sensitivities. Delta and gamma are with respect to the forward F.
// Vega is per 1.00 of volatility (divide by 100 for "per vol point").
// Theta is the change in value per year of calendar time passing, holding F, sigma and the
// short rate r = -ln(df)/T constant (divide by 365 for per-day decay).
double black76_delta(double F, double K, double T, double sigma, double df, int is_call) noexcept;
double black76_gamma(double F, double K, double T, double sigma, double df) noexcept;
double black76_vega(double F, double K, double T, double sigma, double df) noexcept;
double black76_theta(double F, double K, double T, double sigma, double df, int is_call) noexcept;
double black76_vanna(double F, double K, double T, double sigma, double df) noexcept;
double black76_volga(double F, double K, double T, double sigma, double df) noexcept;

// Implied volatility by safeguarded Newton-Raphson (bisection fallback inside a bracket).
// Returns NaN when the price is outside the no-arbitrage bounds
//   call: df*max(F-K,0) <= C < df*F      put: df*max(K-F,0) <= P < df*K
// or when inputs are non-finite / non-positive.
double black76_implied_vol(double price, double F, double K, double T, double df, int is_call,
                           double tol = 1e-10, int max_iter = 100) noexcept;

// ---- Black-Scholes-Merton on spot with continuous yield q -------------------------------
// Equivalent to Black-76 with F = S exp((r-q)T), df = exp(-rT).
double bs_price(double S, double K, double T, double r, double q, double sigma,
                int is_call) noexcept;

}  // namespace nvlcore
