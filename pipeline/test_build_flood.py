import unittest

from build_flood import calibration, calibrated_extent, choose_sensor, preferred_sensor


class FloodCalibrationTests(unittest.TestCase):
    def test_calibration_uses_median_of_positive_overlap_ratios(self):
        key = ("A", "state")
        source = {
            year: {key: {"flood_km2": value, "nodata_km2": 0}}
            for year, value in ((2015, 10), (2016, 20), (2017, 0), (2018, 40))
        }
        sentinel = {
            year: {key: {"flood_km2": value, "nodata_km2": 0}}
            for year, value in ((2015, 20), (2016, 20), (2017, 5), (2018, 80))
        }

        factor, count = calibration(key, source, sentinel, 100)

        self.assertEqual(factor, 2)
        self.assertEqual(count, 3)

    def test_calibration_is_unavailable_with_too_few_positive_pairs(self):
        key = ("A", "state")
        source = {2015: {key: {"flood_km2": 1, "nodata_km2": 0}}}
        sentinel = {2015: {key: {"flood_km2": 2, "nodata_km2": 0}}}

        self.assertEqual(calibration(key, source, sentinel, 100), (None, 1))

    def test_calibration_rejects_overlap_years_with_poor_coverage(self):
        key = ("A", "state")
        source = {
            year: {key: {"flood_km2": 10, "nodata_km2": 60}}
            for year in (2015, 2016, 2017)
        }
        sentinel = {
            year: {key: {"flood_km2": 20, "nodata_km2": 0}}
            for year in (2015, 2016, 2017)
        }

        self.assertEqual(calibration(key, source, sentinel, 100), (None, 0))

    def test_sensor_priority_changes_after_sentinel_begins(self):
        available = {"s1": {}, "jrc": {}, "modis": {}}

        self.assertEqual(preferred_sensor(2014, available), "jrc")
        self.assertEqual(preferred_sensor(2015, available), "s1")
        self.assertEqual(preferred_sensor(2020, {"jrc": {}, "modis": {}}), "jrc")
        self.assertEqual(preferred_sensor(2026, {"modis": {}}), "modis")
        self.assertIsNone(preferred_sensor(2000, {"s1": {}}))

    def test_sensor_selection_falls_back_when_preferred_source_lacks_coverage(self):
        candidates = {
            "jrc": {"nodata_km2": 90},
            "modis": {"nodata_km2": 40},
        }

        self.assertEqual(choose_sensor(2010, candidates, 100), ("modis", True))

    def test_low_coverage_source_is_reported_but_not_used_as_an_estimate(self):
        candidates = {
            "jrc": {"nodata_km2": 95},
            "modis": {"nodata_km2": 80},
        }

        self.assertEqual(choose_sensor(2010, candidates, 100), ("modis", False))

    def test_unavailable_calibration_does_not_emit_a_harmonized_estimate(self):
        self.assertIsNone(calibrated_extent(12, None, 100))
        self.assertEqual(calibrated_extent(12, 2, 20), 20)


if __name__ == "__main__":
    unittest.main()
