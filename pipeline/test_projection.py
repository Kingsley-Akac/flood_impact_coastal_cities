import unittest

from projection import mann_kendall_p, project, theil_sen


class ProjectionTests(unittest.TestCase):
    def test_theil_sen_recovers_exact_line(self):
        points = [(x, 2 * x + 1) for x in range(10)]
        slope, intercept = theil_sen(points)
        self.assertAlmostEqual(slope, 2)
        self.assertAlmostEqual(intercept, 1)

    def test_theil_sen_ignores_single_outlier(self):
        points = [(x, 10 + x) for x in range(11)]
        points[5] = (5, 500)
        slope, _ = theil_sen(points)
        self.assertAlmostEqual(slope, 1)

    def test_mann_kendall_detects_monotonic_series(self):
        self.assertLess(mann_kendall_p(list(range(11))), 0.01)
        self.assertEqual(mann_kendall_p([5] * 11), 1.0)

    def test_projection_labels_and_brackets_estimate(self):
        points = [(2016 + i, 10 + 2 * i + (1 if i % 2 else -1)) for i in range(11)]
        result = project(points)
        first = result[0]
        self.assertEqual(first["year"], 2030)
        self.assertEqual(first["trend"], "rising")
        self.assertLessEqual(first["low_km2"], first["flood_km2"])
        self.assertGreaterEqual(first["high_km2"], first["flood_km2"])

    def test_projection_never_negative(self):
        points = [(2016 + i, 50 - 5 * i) for i in range(11)]
        for row in project(points):
            self.assertGreaterEqual(row["flood_km2"], 0)
            self.assertGreaterEqual(row["low_km2"], 0)

    def test_too_few_points_returns_none(self):
        self.assertIsNone(project([(2016, 1), (2017, 2)]))


if __name__ == "__main__":
    unittest.main()
