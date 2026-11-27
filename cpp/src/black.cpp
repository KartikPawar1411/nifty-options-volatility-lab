#include "nvlcore/black.hpp"

#include <algorithm>
#include <cmath>

namespace nvlcore {

namespace {

constexpr double kPi = 3.14159265358979323846;
constexpr double kInvSqrt2Pi = 0.39894228040143267794;  // 1/sqrt(2 pi)
constexpr double kInvSqrt2 = 0.70710678118654752440;    // 1/sqrt(2)
constexpr double kVolLo = 1e-6;
constexpr double kVolHi = 10.0;  // 1000% vol: anything above is treated as "no solution"

inline bool valid_inputs(double F, double K, double T, double df) noexcept {
    return std::isfinite(F) && std::isfinite(K) && std::isfinite(T) && std::isfinite(df) &&
           F > 0.0 && K > 0.0 && T > 0.0 && df > 0.0;
}

struct D12 {
    double d1;
    double d2;
    double sqrt_t;
};

inline D12 d12(double F, double K, double T, double sigma) noexcept {
    const double sqrt_t = std::sqrt(T);
    const double sig_sqrt_t = sigma * sqrt_t;
    const double d1 = (std::log(F / K) + 0.5 * sigma * sigma * T) / sig_sqrt_t;
    return {d1, d1 - sig_sqrt_t, sqrt_t};
}

}  // namespace

double norm_pdf(double x) noexcept { return kInvSqrt2Pi * std::exp(-0.5 * x * x); }

double norm_cdf(double x) noexcept { return 0.5 * std::erfc(-x * kInvSqrt2); }

double black76_price(double F, double K, double T, double sigma, double df,
                     int is_call) noexcept {
    if (!valid_inputs(F, K, T, df) || !std::isfinite(sigma) || sigma < 0.0) return kNaN;
    if (sigma == 0.0) {
        return is_call > 0 ? df * std::max(F - K, 0.0) : df * std::max(K - F, 0.0);
    }
    const D12 d = d12(F, K, T, sigma);
    if (is_call > 0) return df * (F * norm_cdf(d.d1) - K * norm_cdf(d.d2));
    return df * (K * norm_cdf(-d.d2) - F * norm_cdf(-d.d1));
}

double black76_delta(double F, double K, double T, double sigma, double df,
                     int is_call) noexcept {
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    return is_call > 0 ? df * norm_cdf(d.d1) : -df * norm_cdf(-d.d1);
}

double black76_gamma(double F, double K, double T, double sigma, double df) noexcept {
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    return df * norm_pdf(d.d1) / (F * sigma * d.sqrt_t);
}

double black76_vega(double F, double K, double T, double sigma, double df) noexcept {
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    return df * F * norm_pdf(d.d1) * d.sqrt_t;
}

double black76_theta(double F, double K, double T, double sigma, double df,
                     int is_call) noexcept {
    // V = df * B(F,K,sigma,T), df = exp(-rT).  dV/dT = -r V + df * F n(d1) sigma / (2 sqrt T).
    // Theta = -dV/dT (value change as calendar time passes).
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    const double r = -std::log(df) / T;
    const double value = black76_price(F, K, T, sigma, df, is_call);
    return r * value - df * F * norm_pdf(d.d1) * sigma / (2.0 * d.sqrt_t);
}

double black76_vanna(double F, double K, double T, double sigma, double df) noexcept {
    // d(delta)/d(sigma) = -df n(d1) d2 / sigma
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    return -df * norm_pdf(d.d1) * d.d2 / sigma;
}

double black76_volga(double F, double K, double T, double sigma, double df) noexcept {
    // d(vega)/d(sigma) = vega * d1 d2 / sigma
    if (!valid_inputs(F, K, T, df) || !(sigma > 0.0)) return kNaN;
    const D12 d = d12(F, K, T, sigma);
    return df * F * norm_pdf(d.d1) * d.sqrt_t * d.d1 * d.d2 / sigma;
}

double black76_implied_vol(double price, double F, double K, double T, double df, int is_call,
                           double tol, int max_iter) noexcept {
    if (!valid_inputs(F, K, T, df) || !std::isfinite(price) || price <= 0.0) return kNaN;

    const double intrinsic = is_call > 0 ? df * std::max(F - K, 0.0) : df * std::max(K - F, 0.0);
    const double upper = is_call > 0 ? df * F : df * K;
    if (price < intrinsic - 1e-12 || price >= upper) return kNaN;
    if (price - intrinsic < 1e-14) return kNaN;  // zero time value: vol not identified

    // Initial guess: Brenner-Subrahmanyam ATM approximation, clipped to the bracket.
    double sigma = std::sqrt(2.0 * kPi / T) * price / (df * F);
    sigma = std::clamp(sigma, 0.01, 3.0);

    double lo = kVolLo;
    double hi = kVolHi;
    if (black76_price(F, K, T, hi, df, is_call) < price) return kNaN;

    for (int i = 0; i < max_iter; ++i) {
        const double diff = black76_price(F, K, T, sigma, df, is_call) - price;
        if (std::fabs(diff) < tol) return sigma;
        if (diff > 0.0) hi = sigma; else lo = sigma;  // price is increasing in sigma
        const double vega = black76_vega(F, K, T, sigma, df);
        double next = (vega > 1e-14) ? sigma - diff / vega : 0.5 * (lo + hi);
        if (!(next > lo && next < hi)) next = 0.5 * (lo + hi);  // Newton left bracket: bisect
        if (std::fabs(next - sigma) < 1e-14) return next;
        sigma = next;
    }
    // Did not reach tolerance; accept only if the residual is small relative to price.
    const double resid = std::fabs(black76_price(F, K, T, sigma, df, is_call) - price);
    return resid < 1e-7 * std::max(1.0, price) ? sigma : kNaN;
}

double bs_price(double S, double K, double T, double r, double q, double sigma,
                int is_call) noexcept {
    if (!std::isfinite(S) || !std::isfinite(r) || !std::isfinite(q) || S <= 0.0 || T <= 0.0)
        return kNaN;
    const double F = S * std::exp((r - q) * T);
    const double df = std::exp(-r * T);
    return black76_price(F, K, T, sigma, df, is_call);
}

}  // namespace nvlcore
