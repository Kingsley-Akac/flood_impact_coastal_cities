import unittest

from change_summary import slope


class ChangeSummaryTests(unittest.TestCase):
    def test_slope_finds_constant_annual_change(self):
        self.assertEqual(slope([(2016, 10), (2017, 12), (2018, 14)]), 2)

    def test_slope_returns_none_for_one_year(self):
        self.assertIsNone(slope([(2020, 10)]))

    def test_slope_handles_no_change(self):
        self.assertEqual(slope([(2016, 10), (2017, 10), (2018, 10)]), 0)


if __name__ == "__main__":
    unittest.main()
