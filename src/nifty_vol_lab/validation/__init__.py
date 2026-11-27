"""Data validation checks.

Each check returns zero or more :class:`Issue` objects; checks never mutate or drop data.
Severity semantics:

* ``error``   — the dataset is not loaded (e.g. file is for a different date, schema broken).
* ``warning`` — loaded, but the issue is surfaced in the dashboards' data-quality panel.
* ``info``    — documented property of the data (e.g. theoretical settlement prices).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from nifty_vol_lab.calendars import TradingCalendar, now_ist


@dataclass(frozen=True)
class Issue:
    check: str
    severity: str  # error | warning | info
    n_affected: int
    detail: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class ValidationReport:
    dataset: str
    issues: list[Issue] = field(default_factory=list)

    def extend(self, issues: Iterable[Issue]) -> None:
        self.issues.extend(issues)

    @property
    def blocking(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    def summary(self) -> str:
        if not self.issues:
            return f"{self.dataset}: all checks passed"
        parts = [f"{i.severity}:{i.check}({i.n_affected})" for i in self.issues]
        return f"{self.dataset}: " + ", ".join(parts)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [i.as_dict() for i in self.issues],
            columns=["check", "severity", "n_affected", "detail"],
        )


# ----------------------------------------------------------------------------- generic checks
def check_nulls(df: pd.DataFrame, columns: Sequence[str], severity: str = "warning") -> list[Issue]:
    out = []
    for c in columns:
        n = int(df[c].isna().sum()) if c in df.columns else len(df)
        if n:
            out.append(Issue("nulls", severity, n, f"{n} null values in '{c}'"))
    return out


def check_duplicates(df: pd.DataFrame, key: Sequence[str]) -> list[Issue]:
    """Exact duplicate rows are informational; same key with different values is an error."""
    dup_key = df.duplicated(list(key), keep=False)
    if not dup_key.any():
        return []
    exact = df[dup_key].duplicated(keep=False)
    n_exact = int(exact.sum())
    n_conflict = int(dup_key.sum()) - n_exact
    out = []
    if n_exact:
        out.append(
            Issue(
                "duplicates_exact",
                "info",
                n_exact,
                f"{n_exact} exact duplicate rows on key {list(key)} (deduplicated)",
            )
        )
    if n_conflict:
        out.append(
            Issue(
                "duplicates_conflicting",
                "error",
                n_conflict,
                f"{n_conflict} rows share key {list(key)} with different values",
            )
        )
    return out


def check_date_matches(observed: Iterable[date], expected: date, name: str) -> list[Issue]:
    obs = set(observed)
    if obs and obs != {expected}:
        return [
            Issue(
                "date_mismatch",
                "error",
                len(obs),
                f"{name}: file for {expected} contains dates {sorted(obs)[:5]}",
            )
        ]
    return []


def check_not_future(observed: Iterable[date]) -> list[Issue]:
    today = now_ist().date()
    bad = sorted(d for d in set(observed) if d > today)
    return (
        [Issue("future_date", "error", len(bad), f"dates after today (IST): {bad[:5]}")]
        if bad
        else []
    )


def check_weekend(observed: Iterable[date]) -> list[Issue]:
    bad = sorted(d for d in set(observed) if d.weekday() >= 5)
    return (
        [
            Issue(
                "weekend_date",
                "warning",
                len(bad),
                f"observations dated on a weekend: {bad[:5]} (special sessions exist; verify)",
            )
        ]
        if bad
        else []
    )


def check_range(
    df: pd.DataFrame,
    column: str,
    lo: float,
    hi: float,
    severity: str = "warning",
    label: str | None = None,
) -> list[Issue]:
    s = pd.to_numeric(df[column], errors="coerce")
    bad = s[(s < lo) | (s > hi)]
    if bad.empty:
        return []
    return [
        Issue(
            "out_of_range",
            severity,
            len(bad),
            f"{label or column}: {len(bad)} values outside [{lo}, {hi}] "
            f"(e.g. {bad.head(3).round(4).tolist()})",
        )
    ]


def check_non_negative(df: pd.DataFrame, columns: Sequence[str]) -> list[Issue]:
    out = []
    for c in columns:
        n = int((pd.to_numeric(df[c], errors="coerce") < 0).sum())
        if n:
            out.append(Issue("negative_value", "error", n, f"{n} negative values in '{c}'"))
    return out


def robust_zscores(x: pd.Series) -> pd.Series:
    """(x - median) / (1.4826 * MAD). Robust to the outliers it is meant to find."""
    med = x.median()
    mad = (x - med).abs().median()
    if not np.isfinite(mad) or mad == 0:
        return pd.Series(0.0, index=x.index)
    return (x - med) / (1.4826 * mad)


def check_outlier_changes(series: pd.Series, threshold: float, label: str) -> list[Issue]:
    """Flag (never remove) daily changes whose robust z-score exceeds ``threshold``."""
    s = series.dropna()
    if len(s) < 20:
        return []
    z = robust_zscores(s.diff().dropna())
    hits = z[z.abs() > threshold]
    if hits.empty:
        return []
    dates = [pd.Timestamp(d).date().isoformat() for d in hits.index[:5]]
    return [
        Issue(
            "outlier_change",
            "warning",
            len(hits),
            f"{label}: {len(hits)} daily changes with |robust z| > {threshold} on {dates}",
        )
    ]


def check_calendar_gaps(observed: Iterable[date], cal: TradingCalendar, label: str) -> list[Issue]:
    missing = cal.missing_from(observed)
    if not missing:
        return []
    return [
        Issue(
            "missing_observations",
            "warning",
            len(missing),
            f"{label}: no observation on {len(missing)} trading days "
            f"(first: {[d.isoformat() for d in missing[:5]]})",
        )
    ]


def check_staleness(
    last_date: date | None, cal: TradingCalendar, max_days: int, label: str
) -> list[Issue]:
    if last_date is None or cal.last is None:
        return [Issue("stale", "warning", 1, f"{label}: no observations")]
    lag = cal.trading_days_between(last_date, cal.last)
    if lag > max_days:
        return [
            Issue(
                "stale",
                "warning",
                lag,
                f"{label}: last observation {last_date} is {lag} trading days old",
            )
        ]
    return []


# ----------------------------------------------------------------------------- dataset checks
def validate_derivatives_panel(df: pd.DataFrame, trade_date: date) -> ValidationReport:
    rep = ValidationReport("nse_derivatives")
    rep.extend(check_date_matches(df["trade_date"], trade_date, "bhavcopy"))
    rep.extend(check_not_future(df["trade_date"]))
    rep.extend(
        check_duplicates(df, ["symbol", "instrument_type", "expiry_date", "strike", "option_type"])
    )
    rep.extend(
        check_non_negative(df, ["close", "settlement_price", "volume_contracts", "oi_units"])
    )
    rep.extend(check_nulls(df, ["settlement_price", "underlying_price", "lot_size"]))
    bad_exp = int((pd.to_datetime(df["expiry_date"]) < pd.Timestamp(trade_date)).sum())
    if bad_exp:
        rep.extend(
            [
                Issue(
                    "expiry_before_trade_date",
                    "error",
                    bad_exp,
                    "contracts with expiry before the trade date",
                )
            ]
        )
    untraded = int((df["volume_contracts"] == 0).sum())
    if untraded:
        rep.extend(
            [
                Issue(
                    "theoretical_settlement",
                    "info",
                    untraded,
                    f"{untraded} contracts did not trade; their settlement price is an "
                    "exchange-computed theoretical value and is excluded from IV fits",
                )
            ]
        )
    is_opt = df["option_type"].notna()
    theo = int(
        (
            is_opt
            & (df["volume_contracts"] > 0)
            & ((df["settlement_price"] - df["close"]).abs() >= 0.005)
        ).sum()
    )
    if theo:
        rep.extend(
            [
                Issue(
                    "traded_option_theoretical_settlement",
                    "info",
                    theo,
                    f"{theo} traded options have SttlmPric != ClsPric (no trade in the "
                    "closing window: settlement is exchange-theoretical); excluded from IV",
                )
            ]
        )
    lot = df["lot_size"].replace(0, np.nan)
    non_int = int(((df["oi_units"] % lot) != 0).sum())
    if non_int:
        rep.extend(
            [
                Issue(
                    "oi_not_lot_multiple",
                    "info",
                    non_int,
                    f"{non_int} contracts have open interest not divisible by the current "
                    "lot size (positions opened under a previous lot size)",
                )
            ]
        )
    return rep


def validate_index_close(df: pd.DataFrame, trade_date: date) -> ValidationReport:
    rep = ValidationReport("nse_index_close")
    rep.extend(check_date_matches(df["index_date"], trade_date, "ind_close_all"))
    rep.extend(check_duplicates(df, ["index_name"]))
    rep.extend(check_nulls(df, ["close"]))
    rep.extend(check_non_negative(df, ["close"]))
    return rep


def validate_yields(
    df: pd.DataFrame, column: str, lo: float, hi: float, dataset: str
) -> ValidationReport:
    rep = ValidationReport(dataset)
    rep.extend(check_nulls(df, [column]))
    rep.extend(check_range(df, column, lo, hi, label=f"{dataset}.{column} (%)"))
    rep.extend(check_not_future(df["date"]))
    rep.extend(check_weekend(df["date"]))
    return rep
