// pybind11 bindings. Every scalar kernel is exposed through py::vectorize, so the Python
// functions accept scalars or NumPy arrays and broadcast like ufuncs.
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>

#include "nvlcore/black.hpp"

namespace py = pybind11;
using namespace nvlcore;

namespace {
double iv_default(double price, double F, double K, double T, double df, int is_call) {
    return black76_implied_vol(price, F, K, T, df, is_call);
}
}  // namespace

PYBIND11_MODULE(_core, m) {
    m.doc() = "nifty_vol_lab C++ core (nvlcore): Black-76 / Black-Scholes pricing, Greeks, implied vol";

    m.def("norm_cdf", py::vectorize(norm_cdf), py::arg("x"));
    m.def("norm_pdf", py::vectorize(norm_pdf), py::arg("x"));

    m.def("black76_price", py::vectorize(black76_price), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"), py::arg("is_call"));
    m.def("black76_delta", py::vectorize(black76_delta), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"), py::arg("is_call"));
    m.def("black76_gamma", py::vectorize(black76_gamma), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"));
    m.def("black76_vega", py::vectorize(black76_vega), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"));
    m.def("black76_theta", py::vectorize(black76_theta), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"), py::arg("is_call"));
    m.def("black76_vanna", py::vectorize(black76_vanna), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"));
    m.def("black76_volga", py::vectorize(black76_volga), py::arg("F"), py::arg("K"),
          py::arg("T"), py::arg("sigma"), py::arg("df"));
    m.def("black76_implied_vol", py::vectorize(iv_default), py::arg("price"), py::arg("F"),
          py::arg("K"), py::arg("T"), py::arg("df"), py::arg("is_call"),
          "Implied vol (NaN outside no-arbitrage bounds).");
    m.def("bs_price", py::vectorize(bs_price), py::arg("S"), py::arg("K"), py::arg("T"),
          py::arg("r"), py::arg("q"), py::arg("sigma"), py::arg("is_call"));
}
