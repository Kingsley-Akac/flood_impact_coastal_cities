"""Stage 2 — annual flood extent (Jul–Nov) for coastal states and cities, 2000–2026.

Three sensors, each reduced to km² of seasonally flooded land per region & year:
  s1    Sentinel-1 SAR (2015–)   VV < -18 dB in ≥2 acquisitions; excludes surfaces
                                 that are also dark in the dry season (Jan–Mar)
  jrc   JRC Global Surface Water monthly history (Landsat, 2000–2021):
                                 water in ≥2 July–November months, with ≥3
                                 observed months
  modis MODIS Terra MOD09A1 8-day (2000–): MNDWI>0 & NDVI<0.15 in ≥2 clear composites
All exclude permanent water (JRC seasonality ≥ 10 months) and terrain with
slope ≥ 5°. Regions come from stage 1 (dashboard/data/*.geojson); cities use
a 10 km radius.

Writes pipeline/raw/flood_{s1,jrc,modis}.csv.  build_flood.py merges them.
Usage: python pipeline/flood.py [--sensors s1 jrc modis] [--years 2022] [--force]
"""
import argparse, csv, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
import ee

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "dashboard", "data")
RAW = os.path.join(HERE, "raw")
LAST = 2026
YEARS = {"s1": range(2015, LAST + 1), "jrc": range(2000, 2022), "modis": range(2000, LAST + 1)}
SEASON = ("07-01", "12-01")
CITY_RADIUS_M = 10_000
METHODS = {
    "s1": "sentinel1_sameyear_dry_v1",
    "jrc": "jrc_monthly_slope5_v1",
    "modis": "modis_slope5_v1",
}
REGION_KEYS = set()


def init(project):
    ee.Initialize(project=project)
    global REGIONS, AOI, PERM, SLOPE_OK, REGION_KEYS
    st = json.load(open(os.path.join(DATA, "states.geojson")))["features"]
    ct = json.load(open(os.path.join(DATA, "cities.geojson")))["features"]
    REGION_KEYS = {
        (f["properties"]["name"], "state")
        for f in st if f["properties"]["coastal"]
    } | {(f["properties"]["name"], "city") for f in ct}
    feats = [ee.Feature(ee.Geometry(f["geometry"]), {"id": f["properties"]["name"], "kind": "state"})
             for f in st if f["properties"]["coastal"]]
    feats += [ee.Feature(ee.Geometry(f["geometry"]).buffer(CITY_RADIUS_M), {"id": f["properties"]["name"], "kind": "city"})
              for f in ct]
    REGIONS = ee.FeatureCollection(feats)
    AOI = REGIONS.geometry()
    PERM = ee.Image("JRC/GSW1_4/GlobalSurfaceWater").select("seasonality").unmask(0).gte(10)
    SLOPE_OK = ee.Terrain.slope(ee.Image("USGS/SRTMGL1_003")).lt(5)


def km2(mask):
    return ee.Image.pixelArea().divide(1e6).updateMask(mask)


def reduce(img, scale, tile=8):
    fc = img.reduceRegions(collection=REGIONS, reducer=ee.Reducer.sum(), scale=scale, tileScale=tile)
    return fc.getInfo()["features"]


def rows(y, feats, keys, **extra):
    return [{"year": y, "id": f["properties"]["id"], "kind": f["properties"]["kind"],
             **{k: round(f["properties"].get(k, 0) or 0, 3) for k in keys}, **extra} for f in feats]


# ---------- Sentinel-1 ----------
def s1_col(start, end):
    return (ee.ImageCollection("COPERNICUS/S1_GRD").filterBounds(AOI).filterDate(start, end)
            .filter(ee.Filter.eq("instrumentMode", "IW"))
            .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV")).select("VV"))


def s1_dark(col):
    return col.map(lambda i: i.focalMedian(30, "circle", "meters").lt(-18))


def s1_dry_dark(y):
    col = s1_col(f"{y}-01-01", f"{y}-04-01")
    n_images = col.size().getInfo()
    if n_images < 1:
        raise ValueError(f"Sentinel-1 has only {n_images} dry-season acquisitions in {y}")
    return s1_dark(col).mean().gt(0.5).unmask(0)


def s1_year(y):
    col = s1_col(f"{y}-{SEASON[0]}", f"{y}-{SEASON[1]}")
    n_images = col.size().getInfo()
    if n_images < 2:
        raise ValueError(f"Sentinel-1 has only {n_images} acquisitions in {y}'s flood season")
    wc = s1_dark(col).sum()
    valid = col.select("VV").count().unmask(0).gte(2)
    flood = wc.unmask(0).gte(2).And(valid).And(s1_dry_dark(y).Not()).And(PERM.Not()).And(SLOPE_OK)
    img = (km2(flood).rename("flood_km2")
           .addBands(km2(valid.Not()).rename("nodata_km2")))
    feats = reduce(img, 30)
    return rows(y, feats, ["flood_km2", "nodata_km2"],
                n_images=n_images, method=METHODS["s1"])


# ---------- JRC monthly (Landsat) ----------
def jrc_year(y):
    water = (ee.ImageCollection("JRC/GSW1_4/MonthlyHistory")
             .filterDate(f"{y}-{SEASON[0]}", f"{y}-{SEASON[1]}")
             .select("water"))
    wet_months = water.map(lambda i: i.eq(2)).sum().unmask(0)
    observed_months = water.map(lambda i: i.neq(0)).sum().unmask(0)
    valid = observed_months.gte(3)
    flood = wet_months.gte(2).And(valid).And(PERM.Not()).And(SLOPE_OK)
    img = (km2(flood).rename("flood_km2")
           .addBands(km2(valid.Not()).rename("nodata_km2"))
           .addBands(ee.Image.pixelArea().divide(1e6).rename("total_km2")))
    return rows(y, reduce(img, 30), ["flood_km2", "nodata_km2", "total_km2"],
                n_images=water.size().getInfo(), method=METHODS["jrc"])


# ---------- MODIS ----------
def modis_year(y):
    col = ee.ImageCollection("MODIS/061/MOD09A1").filterDate(f"{y}-{SEASON[0]}", f"{y}-{SEASON[1]}")

    def f(i):
        qa = i.select("StateQA")
        clear = qa.bitwiseAnd(3).eq(0).And(qa.bitwiseAnd(4).eq(0))
        g, s, r, n = [i.select(b) for b in ("sur_refl_b04", "sur_refl_b06", "sur_refl_b01", "sur_refl_b02")]
        water = (g.subtract(s).divide(g.add(s)).gt(0)
                 .And(n.subtract(r).divide(n.add(r)).lt(0.15)))
        return water.updateMask(clear).rename("w").addBands(clear.selfMask().rename("c"))
    w = col.map(f)
    wc, cc = w.select("w").sum().unmask(0), w.select("c").count().unmask(0)
    valid = cc.gte(2)
    img = (km2(wc.gte(2).And(valid).And(PERM.Not()).And(SLOPE_OK)).rename("flood_km2")
           .addBands(km2(cc.lt(2)).rename("nodata_km2")))
    return rows(y, reduce(img, 500, tile=2), ["flood_km2", "nodata_km2"],
                n_images=col.size().getInfo(), method=METHODS["modis"])


FN = {"s1": s1_year, "jrc": jrc_year, "modis": modis_year}


def retry(fn, y, tries=3):
    for t in range(tries):
        try:
            return fn(y)
        except Exception as e:
            if t == tries - 1:
                raise
            print(f"    retry {y}: {str(e)[:120]}", flush=True); time.sleep(15 * (t + 1))


def run(sensor, years, force, workers):
    years = list(years)
    path = os.path.join(RAW, f"flood_{sensor}.csv")
    done = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                done.setdefault(int(r["year"]), []).append(r)
        done = {
            year: records for year, records in done.items()
            if {(r["id"], r["kind"]) for r in records} == REGION_KEYS
            and all(r.get("method") == METHODS[sensor] for r in records)
        }
    if force:
        done = {year: records for year, records in done.items() if year not in years}
    todo = [y for y in years if y not in done]
    print(f"{sensor}: {len(todo)} years to do", flush=True)
    failed = []
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(retry, FN[sensor], y): y for y in todo}
        for fu in as_completed(futs):
            y = futs[fu]
            try:
                done[y] = fu.result(); print(f"  {sensor} {y} ok", flush=True)
            except Exception as e:
                failed.append(y); print(f"  {sensor} {y} FAILED: {str(e)[:200]}", flush=True)
            # Checkpoint after every year so reruns can resume.
            allr = [r for yy in sorted(done) for r in done[yy]]
            if allr:
                os.makedirs(RAW, exist_ok=True)
                temp_path = path + ".tmp"
                with open(temp_path, "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(allr[0].keys()))
                    w.writeheader()
                    w.writerows(allr)
                os.replace(temp_path, path)
    return failed


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="inspired-anchor-469608-i7")
    ap.add_argument("--sensors", nargs="*", default=["jrc", "modis", "s1"])
    ap.add_argument("--years", nargs="*", type=int)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    if a.workers < 1:
        ap.error("--workers must be at least 1")
    unknown = set(a.sensors) - set(FN)
    if unknown:
        ap.error(f"unknown sensor(s): {', '.join(sorted(unknown))}")
    init(a.project)
    bad = {}
    for s in a.sensors:
        f = run(s, [y for y in YEARS[s] if not a.years or y in a.years], a.force, a.workers)
        if f: bad[s] = f
    if bad:
        sys.exit(f"failed: {bad}")
