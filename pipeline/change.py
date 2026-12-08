"""Stage 3 — shoreline water extent, annual land cover, and flood exposure.

Uses:
  - Sentinel-2 SR for Jul-Nov water extent in each 3 km coastal strip (2016-)
  - Google Dynamic World V1 for annual Jul-Nov land cover (2016-)
  - Sentinel-1 VV for annual flood exposure over land cover (2016-)

Writes dashboard/data/{shoreline_annual.csv,shoreline_summary.csv,
lulc_annual.csv,flood_impact_annual.csv}.
"""
import argparse
import csv
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import ee

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "dashboard", "data")
RAW = os.path.join(ROOT, "pipeline", "raw")
FIRST_YEAR = 2016
LAST_YEAR = 2026
SEASON = ("07-01", "12-01")
CITY_RADIUS_M = 10_000

DW_LABELS = {
    0: "water",
    1: "trees",
    2: "grass",
    3: "flooded_vegetation",
    4: "crops",
    5: "shrub_and_scrub",
    6: "built",
    7: "bare",
    8: "snow_and_ice",
}


def init(project):
    ee.Initialize(project=project)
    global REGIONS, SHORE_REGIONS, DW_AOI, PERM, SLOPE_OK
    states = json.load(open(os.path.join(DATA, "states.geojson"), encoding="utf-8"))["features"]
    cities = json.load(open(os.path.join(DATA, "cities.geojson"), encoding="utf-8"))["features"]
    bands = json.load(open(os.path.join(DATA, "coast_band.geojson"), encoding="utf-8"))["features"]

    state_geom = {
        f["properties"]["name"]: ee.Geometry(f["geometry"])
        for f in states if f["properties"]["coastal"]
    }
    city_geom = {
        f["properties"]["name"]: ee.Geometry(f["geometry"]).buffer(CITY_RADIUS_M)
        for f in cities
    }
    band_geom = {f["properties"]["name"]: ee.Geometry(f["geometry"]) for f in bands}

    feats = []
    shore_feats = []
    for name, geom in sorted(state_geom.items()):
        feats.append(ee.Feature(geom, {"id": name, "kind": "state"}))
        shore_feats.append(ee.Feature(band_geom[name], {"id": name, "kind": "state"}))
    for name, geom in sorted(city_geom.items()):
        feats.append(ee.Feature(geom, {"id": name, "kind": "city"}))
        city_band = band_geom.get(next(
            (f["properties"]["state"] for f in cities
             if f["properties"]["name"] == name),
            "",
        ))
        if city_band:
            shore_feats.append(ee.Feature(geom.intersection(city_band),
                                          {"id": name, "kind": "city"}))
    if not shore_feats:
        raise ValueError("No coastal-strip regions were found")
    REGIONS = ee.FeatureCollection(feats)
    SHORE_REGIONS = ee.FeatureCollection(shore_feats)
    DW_AOI = REGIONS.geometry()
    PERM = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("seasonality").unmask(0).gte(10)
    SLOPE_OK = ee.Terrain.slope(ee.Image("USGS/SRTMGL1_003")).lt(5)


def retry(fn, tries=3):
    for attempt in range(tries):
        try:
            return fn()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(15 * (attempt + 1))


def s2_collection(year):
    def mask_clouds(image):
        qa = image.select("QA60")
        clouds = qa.bitwiseAnd(1 << 10).eq(0).And(qa.bitwiseAnd(1 << 11).eq(0))
        return image.updateMask(clouds)

    return (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
            .filterBounds(DW_AOI)
            .filterDate(f"{year}-{SEASON[0]}", f"{year}-{SEASON[1]}")
            .map(mask_clouds))


def shoreline_year(year):
    col = s2_collection(year)
    n_images = col.size().getInfo()
    if n_images < 3:
        raise ValueError(f"Only {n_images} usable Sentinel-2 images in {year}")

    def mndwi(image):
        green = image.select("B3")
        swir = image.select("B11")
        return green.subtract(swir).divide(green.add(swir)).rename("mndwi")

    mndwi = col.map(mndwi).median()
    water = mndwi.gt(0.1)
    area = ee.Image.pixelArea().divide(1e6).updateMask(water).rename("water_km2")
    fc = area.reduceRegions(
        collection=SHORE_REGIONS,
        reducer=ee.Reducer.sum(),
        scale=30,
        tileScale=4,
    )
    n_images = col.size().getInfo()
    return [
        {
            "year": year,
            "id": f["properties"]["id"],
            "kind": f["properties"]["kind"],
            "water_km2": (
                round(f["properties"].get("sum", 0) or 0, 3)
                if n_images >= 10 else ""
            ),
            "n_images": n_images,
            "method": "sentinel2_mndwi_median_v1",
        }
        for f in fc.getInfo()["features"]
    ]


def dynamic_world(year):
    col = (ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1")
           .filterBounds(DW_AOI)
           .filterDate(f"{year}-{SEASON[0]}", f"{year}-{SEASON[1]}")
           .select("label"))
    n_images = col.size().getInfo()
    if n_images < 3:
        raise ValueError(f"Only {n_images} Dynamic World images in {year}")
    label = col.reduce(ee.Reducer.mode()).rename("label")
    rows = []
    for feature in REGIONS.getInfo()["features"]:
        geom = ee.Geometry(feature["geometry"])
        histogram = (ee.Image(label).reduceRegion(
            reducer=ee.Reducer.frequencyHistogram(),
            geometry=geom,
            scale=30,
            maxPixels=1e13,
            tileScale=4,
        ).get("label").getInfo())
        histogram = histogram or {}
        props = feature["properties"]
        for label_id, name in DW_LABELS.items():
            pixel_count = float(histogram.get(str(label_id), 0))
            rows.append({
                "year": year,
                "id": props["id"],
                "kind": props["kind"],
                "class_id": label_id,
                "class_name": name,
                "area_km2": round(pixel_count * 900 / 1e6, 3),
                "n_images": n_images,
                "method": "dynamic_world_mode_v1",
            })
    return rows


def sentinel1_flood(year):
    bbox = DW_AOI
    season = (ee.ImageCollection("COPERNICUS/S1_GRD")
              .filterBounds(bbox)
              .filterDate(f"{year}-{SEASON[0]}", f"{year}-{SEASON[1]}")
              .filter(ee.Filter.eq("instrumentMode", "IW"))
              .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
              .select("VV"))
    dry = (ee.ImageCollection("COPERNICUS/S1_GRD")
           .filterBounds(bbox)
           .filterDate(f"{year}-01-01", f"{year}-04-01")
           .filter(ee.Filter.eq("instrumentMode", "IW"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
           .select("VV"))
    n_wet = season.size().getInfo()
    n_dry = dry.size().getInfo()
    if n_wet < 2 or n_dry < 1:
        raise ValueError(f"Insufficient Sentinel-1 coverage in {year}: wet={n_wet}, dry={n_dry}")

    wet_dark = season.map(
        lambda image: image.focalMedian(30, "circle", "meters").lt(-18)
    ).sum().gte(2)
    dry_dark = dry.map(
        lambda image: image.focalMedian(30, "circle", "meters").lt(-18)
    ).mean().gt(0.5)
    flood = wet_dark.And(dry_dark.Not()).And(PERM.Not()).And(SLOPE_OK)

    label = (ee.ImageCollection("GOOGLE/DYNAMICWORLD/V1")
             .filterBounds(DW_AOI)
             .filterDate(f"{year}-{SEASON[0]}", f"{year}-{SEASON[1]}")
             .select("label").reduce(ee.Reducer.mode()).rename("label"))
    rows = []
    for feature in REGIONS.getInfo()["features"]:
        geom = ee.Geometry(feature["geometry"])
        histogram = (label.updateMask(flood)
                     .reduceRegion(
                         reducer=ee.Reducer.frequencyHistogram(),
                         geometry=geom,
                         scale=30,
                         maxPixels=1e13,
                         tileScale=4,
                     ).get("label").getInfo())
        histogram = histogram or {}
        props = feature["properties"]
        for label_id, name in DW_LABELS.items():
            pixel_count = float(histogram.get(str(label_id), 0))
            rows.append({
                "year": year,
                "id": props["id"],
                "kind": props["kind"],
                "class_id": label_id,
                "class_name": name,
                "flooded_area_km2": round(pixel_count * 900 / 1e6, 3),
                "n_wet_images": n_wet,
                "n_dry_images": n_dry,
                "method": "sentinel1_dynamic_world_v1",
            })
    return rows


def write_rows(path, rows, fieldnames):
    os.makedirs(DATA, exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, path)


def run_product(name, fn, years, fieldnames):
    path = os.path.join(DATA, name)
    years = set(years)
    rows = []
    failures = []
    successful_years = set()
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {executor.submit(retry, lambda y=y: fn(y)): y for y in years}
        for future in as_completed(futures):
            year = futures[future]
            try:
                result = future.result()
                rows.extend(result)
                successful_years.add(year)
                print(f"{name} {year} ok", flush=True)
            except Exception as exc:
                failures.append(year)
                print(f"{name} {year} FAILED: {str(exc)[:200]}", flush=True)
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as fh:
            rows.extend(
                row for row in csv.DictReader(fh)
                if int(row["year"]) not in successful_years
            )
    rows.sort(key=lambda r: (int(r["year"]), r["kind"], r["id"],
                             int(r.get("class_id", -1))))
    write_rows(path, rows, fieldnames)
    if failures:
        raise RuntimeError(f"{name} failed years: {failures}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="inspired-anchor-469608-i7")
    parser.add_argument("--years", nargs="*", type=int)
    parser.add_argument("--products", nargs="*", default=["shoreline", "lulc", "impact"])
    args = parser.parse_args()
    unknown = set(args.products) - {"shoreline", "lulc", "impact"}
    if unknown:
        parser.error(f"unknown products: {', '.join(sorted(unknown))}")
    init(args.project)
    years = args.years or list(range(FIRST_YEAR, LAST_YEAR + 1))
    try:
        if "shoreline" in args.products:
            run_product(
                "shoreline_annual.csv", shoreline_year, years,
                ["year", "id", "kind", "water_km2", "n_images", "method"],
            )
        if "lulc" in args.products:
            run_product(
                "lulc_annual.csv", dynamic_world, years,
                ["year", "id", "kind", "class_id", "class_name", "area_km2",
                 "n_images", "method"],
            )
        if "impact" in args.products:
            run_product(
                "flood_impact_annual.csv", sentinel1_flood, years,
                ["year", "id", "kind", "class_id", "class_name",
                 "flooded_area_km2", "n_wet_images", "n_dry_images", "method"],
            )
    except RuntimeError as exc:
        sys.exit(str(exc))
