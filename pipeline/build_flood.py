"""Calibrate source overlaps and build one annual flood-extent table.

Older sources use per-region median ratios from at least three positive,
well-covered overlap years. A source must cover at least half the region;
estimates without sufficient coverage or calibration remain blank.

Usage: python pipeline/build_flood.py
"""
import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict

import flood

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")
RAW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "raw")
OUT = os.path.join(DATA, "flood_annual.csv")
FIRST_YEAR = 2000
LAST_YEAR = 2026
MIN_CALIBRATION_PAIRS = 3
MIN_CALIBRATION_COVERAGE = 0.5


def regions():
    states = json.load(open(os.path.join(DATA, "states.geojson"), encoding="utf-8"))["features"]
    cities = json.load(open(os.path.join(DATA, "cities.geojson"), encoding="utf-8"))["features"]
    result = {}
    for feature in states:
        props = feature["properties"]
        if props["coastal"]:
            result[(props["name"], "state")] = float(props["area_km2"])
    for feature in cities:
        result[(feature["properties"]["name"], "city")] = math.pi * (
            flood.CITY_RADIUS_M / 1000
        ) ** 2
    return result


def load_sensor(sensor, expected):
    path = os.path.join(RAW, f"flood_{sensor}.csv")
    if not os.path.exists(path):
        return {}
    grouped = defaultdict(dict)
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("method") != flood.METHODS[sensor]:
                continue
            key = (row["id"], row["kind"])
            if key not in expected:
                raise ValueError(f"{path} contains unknown region {key!r}")
            year = int(row["year"])
            if key in grouped[year]:
                raise ValueError(f"{path} contains duplicate region {key!r} in {year}")
            row["flood_km2"] = float(row["flood_km2"])
            grouped[year][key] = row
    return {
        year: values for year, values in grouped.items()
        if set(values) == set(expected)
    }


def calibration(region_key, observations, s1, capacity):
    ratios = []
    for year, records in observations.items():
        if year not in s1:
            continue
        source_record = records[region_key]
        radar_record = s1[year][region_key]
        if (coverage_fraction(source_record, capacity) < MIN_CALIBRATION_COVERAGE
                or coverage_fraction(radar_record, capacity) < MIN_CALIBRATION_COVERAGE):
            continue
        source = source_record["flood_km2"]
        radar = radar_record["flood_km2"]
        if source > 0 and radar > 0:
            ratios.append(radar / source)
    if len(ratios) < MIN_CALIBRATION_PAIRS:
        return None, len(ratios)
    return statistics.median(ratios), len(ratios)


def preferred_sensor(year, available):
    priority = ("s1", "jrc", "modis") if year >= 2015 else ("jrc", "modis")
    return next((sensor for sensor in priority if sensor in available), None)


def coverage_fraction(record, capacity):
    nodata = float(record["nodata_km2"])
    return max(0.0, min(1.0, (capacity - nodata) / capacity))


def choose_sensor(year, candidates, capacity):
    covered = {
        sensor: record for sensor, record in candidates.items()
        if coverage_fraction(record, capacity) >= MIN_CALIBRATION_COVERAGE
    }
    selected = preferred_sensor(year, covered)
    if selected:
        return selected, True
    if not candidates:
        return None, False
    priority = ("s1", "jrc", "modis") if year >= 2015 else ("jrc", "modis")
    selected = max(
        (sensor for sensor in priority if sensor in candidates),
        key=lambda sensor: coverage_fraction(candidates[sensor], capacity),
    )
    return selected, False


def calibrated_extent(raw, factor, capacity):
    if factor is None:
        return None
    return round(min(raw * factor, capacity), 3)


def build():
    expected = regions()
    sources = {
        sensor: load_sensor(sensor, expected)
        for sensor in ("s1", "jrc", "modis")
    }
    factors = {}
    for sensor in ("jrc", "modis"):
        for key in expected:
            factors[(sensor, key)] = calibration(
                key, sources[sensor], sources["s1"], expected[key]
            )

    os.makedirs(DATA, exist_ok=True)
    temp_path = OUT + ".tmp"
    try:
        with open(temp_path, "w", newline="", encoding="utf-8") as fh:
            columns = (
                "year", "id", "kind", "flood_km2", "source", "source_flood_km2",
                "calibration_factor", "calibration_n", "calibration_status",
                "nodata_km2", "n_images",
            )
            writer = csv.DictWriter(fh, fieldnames=columns)
            writer.writeheader()
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                for key, capacity in sorted(expected.items()):
                    available = {
                        sensor: sources[sensor][year][key]
                        for sensor in sources if year in sources[sensor]
                    }
                    source, adequate_coverage = choose_sensor(year, available, capacity)
                    row = {
                        "year": year,
                        "id": key[0],
                        "kind": key[1],
                        "flood_km2": "",
                        "source": source or "",
                        "source_flood_km2": "",
                        "calibration_factor": "",
                        "calibration_n": 0,
                        "calibration_status": "unavailable",
                        "nodata_km2": "",
                        "n_images": "",
                    }
                    if source:
                        data = available[source]
                        raw = data["flood_km2"]
                        row.update({
                            "source_flood_km2": round(raw, 3),
                            "nodata_km2": data.get("nodata_km2", ""),
                            "n_images": data.get("n_images", ""),
                        })
                        if not adequate_coverage:
                            row["calibration_status"] = "low_coverage"
                        else:
                            factor, pair_count = (
                                (1.0, 0) if source == "s1" else factors[(source, key)]
                            )
                            row["calibration_n"] = pair_count
                            if factor is None:
                                row["calibration_status"] = "insufficient_overlap"
                            else:
                                row["calibration_status"] = (
                                    "sentinel1" if source == "s1" else "median_ratio"
                                )
                                row["calibration_factor"] = round(factor, 6)
                                row["flood_km2"] = calibrated_extent(raw, factor, capacity)
                    writer.writerow(row)
        os.replace(temp_path, OUT)
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    try:
        build()
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"Could not build flood series: {exc}")
