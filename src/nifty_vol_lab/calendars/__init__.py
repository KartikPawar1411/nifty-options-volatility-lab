"""Market calendars and time conventions.

The trading calendar is *evidence based*: a date is a trading day for a segment if, and only
if, the exchange published that segment's end-of-day file for it (recorded in the fetch log).
Weekdays for which the archive returned "not found" are recorded as non-trading. Nothing here
assumes that every weekday trades.
"""

from __future__ import annotations

import bisect
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")

#: NSE equity-derivative and currency-derivative close; used as the option valuation time.
NSE_CLOSE = time(15, 30)


def now_ist() -> datetime:
    return datetime.now(tz=IST)


def now_utc() -> datetime:
    return datetime.now(tz=UTC)


def ist_datetime(d: date, t: time = NSE_CLOSE) -> datetime:
    """Timezone-aware IST datetime for a market-local date and wall-clock time."""
    return datetime.combine(d, t, tzinfo=IST)


def weekdays_between(start: date, end: date) -> list[date]:
    """All Monday-Friday dates in [start, end]. Used only to decide which dates to *try*."""
    out: list[date] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def year_fraction_act365(start: datetime, end: datetime) -> float:
    """ACT/365 year fraction between two aware datetimes (exact seconds / (365*86400))."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("year_fraction_act365 requires timezone-aware datetimes")
    return (end - start).total_seconds() / (365.0 * 86400.0)


def option_time_to_expiry(trade_date: date, expiry: date) -> float:
    """Time to expiry in years from 15:30 IST on trade date to 15:30 IST on expiry (ACT/365)."""
    return year_fraction_act365(ist_datetime(trade_date), ist_datetime(expiry))


@dataclass(frozen=True)
class TradingCalendar:
    """Sorted set of observed trading dates for one market segment."""

    segment: str
    dates: tuple[date, ...]
    non_trading_weekdays: tuple[date, ...] = field(default_factory=tuple)

    @classmethod
    def from_dates(
        cls, segment: str, trading: Iterable[date], non_trading: Iterable[date] = ()
    ) -> TradingCalendar:
        return cls(segment, tuple(sorted(set(trading))), tuple(sorted(set(non_trading))))

    def __len__(self) -> int:
        return len(self.dates)

    def __contains__(self, d: object) -> bool:
        if not isinstance(d, date):
            return False
        i = bisect.bisect_left(self.dates, d)
        return i < len(self.dates) and self.dates[i] == d

    @property
    def first(self) -> date | None:
        return self.dates[0] if self.dates else None

    @property
    def last(self) -> date | None:
        return self.dates[-1] if self.dates else None

    def previous(self, d: date) -> date | None:
        """Last trading date strictly before ``d``."""
        i = bisect.bisect_left(self.dates, d)
        return self.dates[i - 1] if i > 0 else None

    def next(self, d: date) -> date | None:
        """First trading date strictly after ``d``."""
        i = bisect.bisect_right(self.dates, d)
        return self.dates[i] if i < len(self.dates) else None

    def between(self, start: date, end: date) -> list[date]:
        lo = bisect.bisect_left(self.dates, start)
        hi = bisect.bisect_right(self.dates, end)
        return list(self.dates[lo:hi])

    def trading_days_between(self, start: date, end: date) -> int:
        """Number of trading dates in (start, end]."""
        return len(self.between(start + timedelta(days=1), end))

    def missing_from(self, observed: Iterable[date]) -> list[date]:
        """Trading dates (within the observed span) with no observation — gaps to report."""
        obs = sorted(set(observed))
        if not obs:
            return []
        have = set(obs)
        return [d for d in self.between(obs[0], obs[-1]) if d not in have]

    def unexpected_in(self, observed: Iterable[date]) -> list[date]:
        """Observed dates the calendar does not recognise as trading dates."""
        return sorted(d for d in set(observed) if d not in self)
