"""Calendars for month-end financial filings with regular three-month quarters."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

PeriodKind = Literal["standalone", "cumulative", "annual", "instant"]


def month_end_offset(day: date, months: int) -> date:
    """Return the last calendar day of the month displaced by `months`."""
    year, zero_based_month = divmod(12 * (day.year - 1) + day.month - 1 + months, 12)
    month = zero_based_month + 1
    return date(year + 1, month, monthrange(year + 1, month)[1])


@dataclass(frozen=True, slots=True)
class FiscalPeriod:
    """An observed closing date and a reported fiscal-quarter ordinal (1–4)."""

    end: date
    closing_month: int
    quarter: int

    def __post_init__(self) -> None:
        if type(self.end) is not date:
            raise ValueError("end must be a date")
        if type(self.closing_month) is not int or not 1 <= self.closing_month <= 12:
            raise ValueError("closing_month must be an integer from 1 to 12")
        if type(self.quarter) is not int or not 1 <= self.quarter <= 4:
            raise ValueError("quarter must be an integer from 1 to 4")

    @property
    def year_end(self) -> date:
        """Return the year-end that contains this fiscal quarter."""
        months_to_close = (self.closing_month - self.end.month) % 12
        return month_end_offset(self.end, months_to_close)

    @property
    def year_start(self) -> date:
        """Return the first day of a regular twelve-month fiscal year."""
        return month_end_offset(self.year_end, -12) + timedelta(days=1)

    @property
    def regular(self) -> bool:
        """Whether the observed end matches the expected end of this quarter."""
        months_before_close = (4 - self.quarter) * 3
        return self.end == month_end_offset(self.year_end, -months_before_close)

    def bounds(self, kind: PeriodKind, *, comparative: bool = False) -> tuple[date, date]:
        """Return inclusive bounds for a regular period.

        An instant comparative uses the prior fiscal year-end, the usual
        interim balance-sheet comparison. A flow comparative uses the same
        prior-year fiscal window. Verify the filing's printed dates separately.
        """
        if not self.regular:
            raise ValueError("irregular report periods require explicit bounds")
        if kind == "instant":
            instant = month_end_offset(self.year_end, -12) if comparative else self.end
            return instant, instant
        if kind == "annual" and self.quarter != 4:
            raise ValueError("an annual period must end at fiscal year-end")
        if kind not in ("standalone", "cumulative", "annual"):
            raise ValueError("unknown period kind")
        end = month_end_offset(self.end, -12) if comparative else self.end
        months = 3 if kind == "standalone" else 3 * self.quarter
        return month_end_offset(end, -months) + timedelta(days=1), end
