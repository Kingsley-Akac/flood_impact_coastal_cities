"""Summarize shoreline water extent and land-cover change for the dashboard."""
import csv
import json
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")


def slope(values):
    if len(values) < 2:
        return None
    xs = [float(year) for year, value in values]
    ys = [float(value) for year, value in values]
    xbar = sum(xs) / len(xs)
    ybar = sum(ys) / len(ys)
    denominator = sum((x - xbar) ** 2 for x in xs)
    if denominator == 0:
        return None
    return sum((x - xbar) * (y - ybar) for x, y in zip(xs, ys)) / denominator


def write_summary():
    grouped = defaultdict(list)
    with open(os.path.join(DATA, "shoreline_annual.csv"), newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["water_km2"]:
                grouped[(row["id"], row["kind"])].append(row)

    states = json.load(open(os.path.join(DATA, "states.geojson"), encoding="utf-8"))["features"]
    coast_lengths = {
        f["properties"]["name"]: float(f["properties"].get("coastline_km", 0))
        for f in states
    }
    columns = [
        "id", "kind", "baseline_year", "baseline_water_km2", "latest_year",
        "latest_water_km2", "change_km2", "annual_change_km2",
        "coastline_km", "confidence",
    ]
    temp = os.path.join(DATA, "shoreline_summary.csv.tmp")
    with open(temp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for (region_id, kind), rows in sorted(grouped.items()):
            rows.sort(key=lambda r: int(r["year"]))
            points = [(int(r["year"]), float(r["water_km2"])) for r in rows]
            baseline = points[0]
            latest = points[-1]
            rate = slope(points)
            coastline = coast_lengths.get(region_id, 0) if kind == "state" else 0
            confidence = (
                "low"
                if kind == "state" and region_id in {"Ogun", "Cross River"}
                else "standard"
            )
            writer.writerow({
                "id": region_id,
                "kind": kind,
                "baseline_year": baseline[0],
                "baseline_water_km2": round(baseline[1], 3),
                "latest_year": latest[0],
                "latest_water_km2": round(latest[1], 3),
                "change_km2": round(latest[1] - baseline[1], 3),
                "annual_change_km2": "" if rate is None else round(rate, 3),
                "coastline_km": round(coastline, 1),
                "confidence": confidence,
            })
    os.replace(temp, os.path.join(DATA, "shoreline_summary.csv"))


def lulc_summary():
    grouped = defaultdict(dict)
    with open(os.path.join(DATA, "lulc_annual.csv"), newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            grouped[(row["id"], row["kind"], row["class_name"])][int(row["year"])] = float(row["area_km2"])

    columns = ["id", "kind", "class_name", "baseline_year", "baseline_area_km2",
               "latest_year", "latest_area_km2", "change_km2", "annual_change_km2"]
    temp = os.path.join(DATA, "lulc_summary.csv.tmp")
    with open(temp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for (region_id, kind, class_name), years in sorted(grouped.items()):
            ordered = sorted(years.items())
            baseline = ordered[0]
            latest = ordered[-1]
            rate = slope(ordered)
            writer.writerow({
                "id": region_id,
                "kind": kind,
                "class_name": class_name,
                "baseline_year": baseline[0],
                "baseline_area_km2": round(baseline[1], 3),
                "latest_year": latest[0],
                "latest_area_km2": round(latest[1], 3),
                "change_km2": round(latest[1] - baseline[1], 3),
                "annual_change_km2": "" if rate is None else round(rate, 3),
            })
    os.replace(temp, os.path.join(DATA, "lulc_summary.csv"))


if __name__ == "__main__":
    write_summary()
    lulc_summary()
