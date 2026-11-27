from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from nifty_vol_lab.analytics.timeseries import parkinson_vol, rolling_vol, trading_days_per_year
from nifty_vol_lab.calendars import (
    IST,
    TradingCalendar,
    option_time_to_expiry,
    year_fraction_act365,
)
from nifty_vol_lab.validation import check_duplicates, check_outlier_changes, check_range

CAL = TradingCalendar.from_dates(
    "t", [date(2026, 3, d) for d in (2, 3, 5, 6, 9)], [date(2026, 3, 4)]
)


# ----------------------------------------------------------------------------- calendar
def test_calendar_navigation() -> None:
    assert CAL.previous(date(2026, 3, 5)) == date(2026, 3, 3)  # skips the 4th (holiday)
    assert CAL.next(date(2026, 3, 6)) == date(2026, 3, 9)  # skips the weekend
    assert date(2026, 3, 4) not in CAL
    assert CAL.trading_days_between(date(2026, 3, 2), date(2026, 3, 9)) == 4


def test_calendar_gaps_and_unexpected() -> None:
    assert CAL.missing_from([date(2026, 3, 2), date(2026, 3, 6)]) == [
        date(2026, 3, 3),
        date(2026, 3, 5),
    ]
    assert CAL.unexpected_in([date(2026, 3, 4)]) == [date(2026, 3, 4)]


def test_time_to_expiry_act365() -> None:
    assert option_time_to_expiry(date(2026, 3, 2), date(2026, 3, 9)) == pytest.approx(7 / 365)


def test_year_fraction_rejects_naive() -> None:
    with pytest.raises(ValueError):
        year_fraction_act365(datetime(2026, 1, 1), datetime(2026, 2, 1, tzinfo=IST))


# ----------------------------------------------------------------------------- validation
def test_duplicates_exact_vs_conflicting() -> None:
    df = pd.DataFrame({"k": [1, 1, 2, 2], "v": [5, 5, 6, 7]})
    issues = {i.check: i for i in check_duplicates(df, ["k"])}
    assert issues["duplicates_exact"].severity == "info"
    assert issues["duplicates_conflicting"].severity == "error"


def test_outliers_flagged_not_removed() -> None:
    s = pd.Series(np.r_[np.linspace(100, 101, 60), 140, np.linspace(140, 141, 10)])
    issues = check_outlier_changes(s, 6.0, "x")
    assert issues and issues[0].n_affected >= 1
    assert len(s) == 71


def test_range_check() -> None:
    assert check_range(pd.DataFrame({"y": [5.0, 25.0]}), "y", -1, 20)[0].n_affected == 1


# ----------------------------------------------------------------------------- rates
# ----------------------------------------------------------------------------- time series
def test_annualisation_uses_observed_days() -> None:
    idx = pd.bdate_range("2025-01-01", "2025-12-31")
    assert trading_days_per_year(idx) == pytest.approx(261, abs=2)


def test_rolling_and_parkinson_vol_on_constant_series() -> None:
    idx = pd.bdate_range("2025-01-01", periods=60)
    r = pd.Series(0.0, index=idx)
    assert rolling_vol(r, 21, 252).dropna().eq(0).all()
    h, low = pd.Series(101.0, index=idx), pd.Series(99.0, index=idx)
    pv = parkinson_vol(h, low, 21, 252).dropna()
    assert pv.iloc[-1] == pytest.approx(
        math.sqrt(math.log(101 / 99) ** 2 / (4 * math.log(2)) * 252) * 100
    )


# ----------------------------------------------------------------------------- fx
