"""Consistent, unit-explicit number formatting for every table and label."""

from __future__ import annotations

import math


def _ok(x: float | None) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def pct(x: float | None, dp: int = 2) -> str:
    """6.25 → '6.25%' (input already in percent)."""
    return f"{x:.{dp}f}%" if _ok(x) else "—"


def bp(x: float | None, dp: int = 1, signed: bool = True) -> str:
    """12.3 → '+12.3 bp'."""
    if not _ok(x):
        return "—"
    return f"{x:+.{dp}f} bp" if signed else f"{x:.{dp}f} bp"


def pp(x: float | None, dp: int = 2) -> str:
    """Percentage-point change: 0.25 → '+0.25 pp'."""
    return f"{x:+.{dp}f} pp" if _ok(x) else "—"


def vol(x: float | None, dp: int = 2) -> str:
    """Volatility in % p.a.: 14.06 → '14.06 vol'."""
    return f"{x:.{dp}f} vol" if _ok(x) else "—"


def _money(x: float | None, sym: str, unit: str, dp: int, signed: bool) -> str:
    if not _ok(x):
        return "—"
    assert x is not None
    sign = ("+" if x >= 0 else "−") if signed else ("−" if x < 0 else "")
    return f"{sign}{sym}{abs(x):,.{dp}f} {unit}"


def inr_cr(x: float | None, dp: int = 0, signed: bool = False) -> str:
    """₹ crore, sign before the symbol: '+₹47,641 cr'."""
    return _money(x, "₹", "cr", dp, signed)


def usd_mn(x: float | None, dp: int = 0, signed: bool = False) -> str:
    """US$ million, sign before the symbol: '−US$322 mn'."""
    return _money(x, "US$", "mn", dp, signed)


def fx(x: float | None, dp: int = 4) -> str:
    """INR per USD."""
    return f"{x:.{dp}f}" if _ok(x) else "—"


def points(x: float | None, dp: int = 2, signed: bool = False) -> str:
    if not _ok(x):
        return "—"
    return f"{x:+,.{dp}f}" if signed else f"{x:,.{dp}f}"


def signed_pct(x: float | None, dp: int = 2) -> str:
    return f"{x:+.{dp}f}%" if _ok(x) else "—"
