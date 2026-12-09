"""Project annual flood extent to 2030, 2035 and 2040 for every state and city.

Method (per region):
  * Fit window: the Sentinel-1 radar years FIT_START–FIT_END only. Earlier years
    come from MODIS/Landsat with a calibration step, and the sensor switch in
    2015 creates level shifts that would otherwise be read as a trend. 2015 is
    excluded because radar coverage over Nigeria was still sparse that year.
  * Trend: Theil–Sen slope (median of pairwise slopes), robust to single extreme
    flood years such as 2022.
  * Significance: Mann–Kendall test (normal approximation, two-sided).
  * Range: 80% interval from a fixed-seed bootstrap that refits the Theil–Sen
    line on resampled years and adds a resampled residual (year-to-year
    variability), clipped at zero.

Reads dashboard/data/flood_annual.csv, writes dashboard/data/flood_projection.csv.
Usage: python pipeline/projection.py
"""
import csv
import math
import os
import random
import statistics
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")
FIT_START, FIT_END = 2016, 2026
TARGET_YEARS = (2030, 2035, 2040)
MIN_POINTS = 8
BOOTSTRAP = 2000
INTERVAL = (0.10, 0.90)
SIGNIFICANCE = 0.10
FIELDS = ["id", "kind", "year", "flood_km2", "low_km2", "high_km2", "slope_km2_per_yr",
          "pct_per_yr", "trend", "p_value", "fit_start", "fit_end", "n_points", "baseline_km2"]


def theil_sen(points):
    """Return (slope, intercept) of the Theil–Sen line through (x, y) points."""
    slopes = [(y2 - y1) / (x2 - x1) for i, (x1, y1) in enumerate(points)
              for x2, y2 in points[i + 1:] if x2 != x1]
    if not slopes:
        return 0.0, statistics.median(y for _, y in points)
    slope = statistics.median(slopes)
    intercept = statistics.median(y - slope * x for x, y in points)
    return slope, intercept


def mann_kendall_p(values):
    """Two-sided p-value of the Mann–Kendall trend test (no tie correction)."""
    n = len(values)
    s = sum((values[j] > values[i]) - (values[j] < values[i]) for i in range(n) for j in range(i + 1, n))
    var = n * (n - 1) * (2 * n + 5) / 18
    if s == 0 or var == 0:
        return 1.0
    z = (s - math.copysign(1, s)) / math.sqrt(var)
    return math.erfc(abs(z) / math.sqrt(2))


def quantile(sorted_values, q):
    pos = (len(sorted_values) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def project(points, targets=TARGET_YEARS, seed=0):
    """Project a series of (year, value) points. Returns None if too few points."""
    points = sorted(points)
    if len(points) < MIN_POINTS:
        return None
    slope, intercept = theil_sen(points)
    residuals = [y - (slope * x + intercept) for x, y in points]
    rng = random.Random(seed)
    sims = {t: [] for t in targets}
    for _ in range(BOOTSTRAP):
        sample = [rng.choice(points) for _ in points]
        b_slope, b_int = theil_sen(sample)
        for t in targets:
            sims[t].append(max(0.0, b_slope * t + b_int + rng.choice(residuals)))
    values = [y for _, y in points]
    p = mann_kendall_p(values)
    mean = statistics.mean(values)
    out = []
    for t in targets:
        s = sorted(sims[t])
        out.append({
            "year": t,
            "flood_km2": max(0.0, slope * t + intercept),
            "low_km2": quantile(s, INTERVAL[0]),
            "high_km2": quantile(s, INTERVAL[1]),
            "slope_km2_per_yr": slope,
            "pct_per_yr": 100 * slope / mean if mean else 0.0,
            "trend": "no clear trend" if p >= SIGNIFICANCE else ("rising" if slope > 0 else "falling"),
            "p_value": p,
            "n_points": len(points),
            "baseline_km2": slope * points[-1][0] + intercept,
        })
    return out


def main():
    series = defaultdict(list)
    with open(os.path.join(DATA, "flood_annual.csv"), encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            year = int(row["year"])
            if FIT_START <= year <= FIT_END and row["flood_km2"] != "":
                series[(row["id"], row["kind"])].append((year, float(row["flood_km2"])))

    rows = []
    for (rid, kind), points in sorted(series.items(), key=lambda kv: (kv[0][1] != "state", kv[0][0])):
        result = project(points)
        if result is None:
            print(f"  skip {rid}: only {len(points)} points")
            continue
        for r in result:
            rows.append({"id": rid, "kind": kind, "fit_start": FIT_START, "fit_end": FIT_END,
                         **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}})
        r0 = result[0]
        print(f"  {rid:<14} {r0['slope_km2_per_yr']:+7.2f} km²/yr ({r0['pct_per_yr']:+5.1f}%/yr) "
              f"{r0['trend']:<15} p={r0['p_value']:.3f}  2030: {r0['flood_km2']:.1f} "
              f"[{r0['low_km2']:.1f}–{r0['high_km2']:.1f}]")

    out = os.path.join(DATA, "flood_projection.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {out} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
