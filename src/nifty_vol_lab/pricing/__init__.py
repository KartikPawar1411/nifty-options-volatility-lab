"""nifty_vol_lab.pricing — Black-76 kernels with a C++17 core (nvlcore).

``BACKEND`` reports which implementation is active:

* ``"cpp"`` — the compiled pybind11 extension ``nifty_vol_lab.pricing._core`` (default).
* ``"python-reference"`` — the NumPy/SciPy implementation in ``pricing._reference``, used only
  if the extension cannot be imported. A ``RuntimeWarning`` is emitted and dashboards display
  the backend, so the fallback is never silent.

Set ``NIFTYVOL_FORCE_REFERENCE=1`` to force the reference backend (used in tests).
"""

from __future__ import annotations

import importlib
import os
import warnings
from types import ModuleType

from nifty_vol_lab.pricing import _reference

_impl: ModuleType
if os.environ.get("NIFTYVOL_FORCE_REFERENCE") == "1":
    _impl = _reference
    BACKEND = "python-reference"
else:
    try:
        _impl = importlib.import_module("nifty_vol_lab.pricing._core")
        BACKEND = "cpp"
    except ImportError as exc:  # pragma: no cover - depends on build environment
        warnings.warn(
            f"nvlcore C++ extension unavailable ({exc}); using the Python reference backend.",
            RuntimeWarning,
            stacklevel=2,
        )
        _impl = _reference
        BACKEND = "python-reference"

norm_cdf = _impl.norm_cdf
norm_pdf = _impl.norm_pdf
black76_price = _impl.black76_price
black76_delta = _impl.black76_delta
black76_gamma = _impl.black76_gamma
black76_vega = _impl.black76_vega
black76_theta = _impl.black76_theta
black76_vanna = _impl.black76_vanna
black76_volga = _impl.black76_volga
black76_implied_vol = _impl.black76_implied_vol
bs_price = _impl.bs_price

reference = _reference

__all__ = [
    "BACKEND",
    "black76_delta",
    "black76_gamma",
    "black76_implied_vol",
    "black76_price",
    "black76_theta",
    "black76_vanna",
    "black76_vega",
    "black76_volga",
    "bs_price",
    "norm_cdf",
    "norm_pdf",
    "reference",
]
