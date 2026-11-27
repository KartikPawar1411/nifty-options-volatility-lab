// Dependency-free C++ unit tests, run through CTest.
// Each CHECK prints a diagnostic; the process exit code is the number of failures.
#include <cmath>
#include <cstdio>
#include <initializer_list>

#include "nvlcore/black.hpp"

using namespace nvlcore;

static int g_failures = 0;
static int g_checks = 0;

#define CHECK_NEAR(actual, expected, tol)                                                 \
    do {                                                                                  \
        ++g_checks;                                                                       \
        const double a_ = (actual), e_ = (expected);                                      \
        if (!(std::fabs(a_ - e_) <= (tol))) {                                             \
            ++g_failures;                                                                 \
            std::printf("FAIL %s:%d  %s = %.12g, expected %.12g (tol %.1e)\n", __FILE__,  \
                        __LINE__, #actual, a_, e_, static_cast<double>(tol));             \
        }                                                                                 \
    } while (0)

#define CHECK_TRUE(cond)                                                                  \
    do {                                                                                  \
        ++g_checks;                                                                       \
        if (!(cond)) {                                                                    \
            ++g_failures;                                                                 \
            std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond);                   \
        }                                                                                 \
    } while (0)

static void test_textbook_values() {
    // Hull, Options Futures and Other Derivatives, Example 15.6:
    // S=42, K=40, r=10%, sigma=20%, T=0.5, q=0  ->  c = 4.76, p = 0.81
    CHECK_NEAR(bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, +1), 4.7594, 5e-4);
    CHECK_NEAR(bs_price(42, 40, 0.5, 0.10, 0.0, 0.20, -1), 0.8086, 5e-4);
}

static void test_put_call_parity() {
    const double Fs[] = {80.0, 100.0, 125.0};
    const double Ks[] = {70.0, 100.0, 140.0};
    for (double F : Fs)
        for (double K : Ks) {
            const double T = 0.37, sig = 0.23, df = std::exp(-0.065 * T);
            const double c = black76_price(F, K, T, sig, df, +1);
            const double p = black76_price(F, K, T, sig, df, -1);
            CHECK_NEAR(c - p, df * (F - K), 1e-10);
        }
}

static void test_implied_vol_round_trip() {
    int n = 0;
    for (double m = -0.4; m <= 0.401; m += 0.05)
        for (double T : {2.0 / 365.0, 0.08, 0.5, 2.0})
            for (double sig : {0.05, 0.12, 0.3, 0.8})
                for (int cp : {+1, -1}) {
                    const double F = 25000.0, K = F * std::exp(m), df = std::exp(-0.06 * T);
                    const double px = black76_price(F, K, T, sig, df, cp);
                    const double intrinsic =
                        cp > 0 ? df * std::fmax(F - K, 0.0) : df * std::fmax(K - F, 0.0);
                    if (px - intrinsic < 1e-8 * F) continue;  // vol not identified numerically
                    const double iv = black76_implied_vol(px, F, K, T, df, cp);
                    CHECK_NEAR(iv, sig, 1e-6);
                    ++n;
                }
    CHECK_TRUE(n > 200);
}

static void test_no_arbitrage_bounds() {
    const double F = 100, K = 90, T = 0.25, df = 0.985;
    CHECK_TRUE(std::isnan(black76_implied_vol(df * 10.0 - 0.01, F, K, T, df, +1)));  // < intrinsic
    CHECK_TRUE(std::isnan(black76_implied_vol(df * F, F, K, T, df, +1)));            // >= upper
    CHECK_TRUE(std::isnan(black76_implied_vol(-1.0, F, K, T, df, +1)));
    CHECK_TRUE(std::isnan(black76_price(F, K, -0.1, 0.2, df, +1)));
}

static void test_greeks_vs_finite_differences() {
    const double F = 24000, K = 24500, T = 30.0 / 365.0, sig = 0.14, df = std::exp(-0.06 * T);
    // delta uses a small bump (truncation error O(h^2)); gamma a larger one (round-off)
    const double h = 1e-3 * F, hd = 1e-5 * F, hv = 1e-5, ht = 1e-6;
    for (int cp : {+1, -1}) {
        const double up = black76_price(F + h, K, T, sig, df, cp);
        const double dn = black76_price(F - h, K, T, sig, df, cp);
        const double mid = black76_price(F, K, T, sig, df, cp);
        const double upd = black76_price(F + hd, K, T, sig, df, cp);
        const double dnd = black76_price(F - hd, K, T, sig, df, cp);
        CHECK_NEAR(black76_delta(F, K, T, sig, df, cp), (upd - dnd) / (2 * hd), 1e-6);
        CHECK_NEAR(black76_gamma(F, K, T, sig, df), (up - 2 * mid + dn) / (h * h), 1e-7);
        const double vu = black76_price(F, K, T, sig + hv, df, cp);
        const double vd = black76_price(F, K, T, sig - hv, df, cp);
        CHECK_NEAR(black76_vega(F, K, T, sig, df), (vu - vd) / (2 * hv), 1e-3);
        // theta: hold r constant, shrink T (df moves with T)
        const double r = -std::log(df) / T;
        const double tl = black76_price(F, K, T - ht, sig, std::exp(-r * (T - ht)), cp);
        const double th = black76_price(F, K, T + ht, sig, std::exp(-r * (T + ht)), cp);
        CHECK_NEAR(black76_theta(F, K, T, sig, df, cp), -(th - tl) / (2 * ht), 1e-2);
    }
    const double dvu = black76_delta(F, K, T, sig + hv, df, +1);
    const double dvd = black76_delta(F, K, T, sig - hv, df, +1);
    CHECK_NEAR(black76_vanna(F, K, T, sig, df), (dvu - dvd) / (2 * hv), 1e-4);
    const double vgu = black76_vega(F, K, T, sig + hv, df);
    const double vgd = black76_vega(F, K, T, sig - hv, df);
    CHECK_NEAR(black76_volga(F, K, T, sig, df), (vgu - vgd) / (2 * hv), 1e-1);
}

int main() {
    test_textbook_values();
    test_put_call_parity();
    test_implied_vol_round_trip();
    test_no_arbitrage_bounds();
    test_greeks_vs_finite_differences();
    std::printf("%d checks, %d failures\n", g_checks, g_failures);
    return g_failures;
}
