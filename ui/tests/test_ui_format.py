"""Readable dates, times and money (ui_format.py)."""

import os
import sys
import unittest
from datetime import timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui_format

CENTRAL = timezone(timedelta(hours=-6))


class DaysAgoTest(unittest.TestCase):
    def test_today_yesterday_and_days(self):
        self.assertEqual([ui_format.days_ago(days) for days in (0, 1, 3, 214)],
                         ["Today", "Yesterday", "3 days ago", "214 days ago"])

    def test_stale_flag_and_missing_age(self):
        self.assertEqual(ui_format.days_ago(214, stale=True), "214 days ago (stale)")
        self.assertEqual(ui_format.days_ago(None, stale=True), "")


class LocalTimeTest(unittest.TestCase):
    def test_utc_timestamp_in_the_given_zone(self):
        self.assertEqual(ui_format.local_time("2026-12-04T15:59:00Z", CENTRAL), "Dec 4, 09:59")
        self.assertEqual(ui_format.local_time("2026-12-01T03:05:09Z", CENTRAL), "Nov 30, 21:05")

    def test_timestamp_without_a_zone_counts_as_utc(self):
        self.assertEqual(ui_format.local_time("2026-12-04T15:59:00", timezone.utc), "Dec 4, 15:59")

    def test_empty_and_unparseable_values(self):
        self.assertEqual(ui_format.local_time(None), "")
        self.assertEqual(ui_format.local_time(""), "")
        self.assertEqual(ui_format.local_time("date unknown"), "date unknown")


class FormatUsdTest(unittest.TestCase):
    def test_zero_and_unknown(self):
        self.assertEqual(ui_format.format_usd(0), "$0")
        self.assertEqual(ui_format.format_usd(0.0), "$0")
        self.assertEqual(ui_format.format_usd(None), "—")

    def test_under_a_cent_keeps_two_significant_digits(self):
        self.assertEqual(ui_format.format_usd(0.00151), "$0.0015")
        self.assertEqual(ui_format.format_usd(0.000412), "$0.00041")
        self.assertEqual(ui_format.format_usd(0.0024), "$0.0024")
        self.assertEqual(ui_format.format_usd(0.00001), "$0.00001")  # never scientific notation

    def test_a_cent_and_above_drops_trailing_zeros(self):
        self.assertEqual(ui_format.format_usd(0.022), "$0.022")
        self.assertEqual(ui_format.format_usd(1.23456), "$1.2346")
        self.assertEqual(ui_format.format_usd(10), "$10")
        self.assertEqual(ui_format.format_usd(0.3), "$0.3")
        self.assertEqual(ui_format.format_usd(1234.5), "$1,234.5")


if __name__ == "__main__":
    unittest.main()
