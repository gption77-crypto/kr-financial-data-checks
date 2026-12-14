from datetime import date, datetime, timedelta
import unittest

from kr_financial_data_checks.calendar import FiscalPeriod, month_end_offset


class FiscalCalendarTests(unittest.TestCase):
    def test_common_closing_months_and_all_other_months(self):
        for month in range(1, 13):
            with self.subTest(closing_month=month):
                close = month_end_offset(date(2024, month, 1), 0)
                quarter_end = month_end_offset(close, -3)
                period = FiscalPeriod(quarter_end, month, 3)
                self.assertTrue(period.regular)
                self.assertEqual(period.year_end, close)
                self.assertEqual(period.bounds("cumulative"), (period.year_start, quarter_end))
                prior_instant = month_end_offset(close, -12)
                self.assertEqual(period.bounds("instant", comparative=True), (prior_instant, prior_instant))
                self.assertEqual(period.bounds("standalone", comparative=True)[1],
                                 month_end_offset(quarter_end, -12))

    def test_june_close_and_leap_day(self):
        quarter = FiscalPeriod(date(2024, 3, 31), closing_month=6, quarter=3)
        self.assertEqual(quarter.bounds("standalone"), (date(2024, 1, 1), date(2024, 3, 31)))
        self.assertEqual(quarter.bounds("cumulative"), (date(2023, 7, 1), date(2024, 3, 31)))
        self.assertEqual(month_end_offset(date(2024, 3, 10), -1), date(2024, 2, 29))
        self.assertEqual(month_end_offset(date(2024, 2, 29), -12), date(2023, 2, 28))

    def test_year_end_and_instant(self):
        year = FiscalPeriod(date(2024, 8, 31), 8, 4)
        self.assertEqual(year.bounds("annual"), (date(2023, 9, 1), date(2024, 8, 31)))
        self.assertEqual(year.bounds("instant"), (year.end, year.end))
        self.assertEqual(year.bounds("annual", comparative=True),
                         (date(2022, 9, 1), date(2023, 8, 31)))

    def test_fiscal_windows_have_adjacent_endpoints(self):
        second = FiscalPeriod(date(2024, 11, 30), 5, 2)
        first = FiscalPeriod(date(2024, 8, 31), 5, 1)
        self.assertEqual(second.bounds("standalone")[0], first.end + timedelta(days=1))

    def test_irregular_dates_and_wrong_quarter_are_not_projected(self):
        for period in (FiscalPeriod(date(2024, 2, 28), 5, 3), FiscalPeriod(date(2024, 3, 31), 5, 3)):
            with self.subTest(period=period):
                self.assertFalse(period.regular)
                with self.assertRaisesRegex(ValueError, "irregular"):
                    period.bounds("cumulative")

    def test_validation_rejects_invalid_inputs(self):
        for values in ((datetime(2024, 12, 31), 12, 4), (date(2024, 12, 31), 13, 4),
                       (date(2024, 12, 31), 12, True)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                FiscalPeriod(*values)
        with self.assertRaisesRegex(ValueError, "annual"):
            FiscalPeriod(date(2024, 3, 31), 12, 1).bounds("annual")
        with self.assertRaisesRegex(ValueError, "unknown"):
            FiscalPeriod(date(2024, 3, 31), 12, 1).bounds("rolling")
