"""Stage 1 — geography for the dashboard.

Downloads Nigeria's state boundaries (FAO GAUL 2025) from Earth Engine and
derives, locally with shapely:
  * each coastal state's Atlantic coastline and its length (km)
  * a coastal band (±3 km of the coastline) used later for shoreline change
  * coastal city points

Writes dashboard/data/{states,coastline,coast_band,cities}.geojson
Usage: python pipeline/geography.py [--project ID]
"""
import argparse, json, math, os
import ee
from shapely.geometry import shape, mapping, Point, box
from shapely.ops import unary_union, transform

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "dashboard", "data")

COASTAL_STATES = ["Lagos", "Ogun", "Ondo", "Delta", "Bayelsa", "Rivers", "Akwa Ibom", "Cross River"]
NAME_FIX = {"Akwa Lbom": "Akwa Ibom", "Federal Capital Territory": "FCT Abuja"}
CITIES = [  # name, state, lat, lon
    ("Lagos Island", "Lagos", 6.455, 3.394), ("Lekki", "Lagos", 6.468, 3.570),
    ("Badagry", "Lagos", 6.415, 2.886), ("Epe", "Lagos", 6.584, 3.983),
    ("Igbokoda", "Ondo", 6.360, 4.800), ("Ayetoro", "Ondo", 6.110, 4.770),
    ("Warri", "Delta", 5.517, 5.750), ("Burutu", "Delta", 5.350, 5.510),
    ("Yenagoa", "Bayelsa", 4.927, 6.264), ("Brass", "Bayelsa", 4.315, 6.240),
    ("Port Harcourt", "Rivers", 4.815, 7.049), ("Bonny", "Rivers", 4.450, 7.170),
    ("Eket", "Akwa Ibom", 4.645, 7.925), ("Ibeno", "Akwa Ibom", 4.560, 7.990),
    ("Oron", "Akwa Ibom", 4.830, 8.230), ("Calabar", "Cross River", 4.958, 8.327),
]
BAND_KM = 3.0
OPEN_KM = 4.0


def to_km(lat0):
    kx, ky = 111.320 * math.cos(math.radians(lat0)), 110.574
    return lambda x, y, z=None: (x * kx, y * ky)


def from_km(lat0):
    kx, ky = 111.320 * math.cos(math.radians(lat0)), 110.574
    return lambda x, y, z=None: (x / kx, y / ky)


def fetch(fc, simplify_m):
    fc = fc.map(lambda f: f.simplify(simplify_m))
    return fc.getInfo()["features"]


def main(project):
    ee.Initialize(project=project)
    lvl1 = ee.FeatureCollection("FAO/GAUL/2025/level1")
    ng = fetch(lvl1.filter(ee.Filter.eq("GAUL0_NAME", "Nigeria")), 50)
    nbrs = fetch(lvl1.filter(
        ee.Filter.inList("GAUL0_NAME", ["Benin", "Cameroon", "Niger", "Chad"])), 200)

    states = {}
    for f in ng:
        n = f["properties"]["GAUL1_NAME"]
        states[NAME_FIX.get(n, n)] = shape(f["geometry"]).buffer(0)
    land_others = {n: g for n, g in states.items()}
    nbr_union = unary_union([shape(f["geometry"]).buffer(0) for f in nbrs])

    lat0 = 5.5
    km, deg = to_km(lat0), from_km(lat0)
    # Open Atlantic: sea area after a morphological opening that closes river
    # mouths / creeks narrower than ~2*OPEN_KM, so estuary banks are not "coast".
    land_all = transform(km, unary_union(list(states.values()) + [nbr_union]).buffer(0.002))
    sea = transform(km, box(1.5, 2.0, 10.5, 7.5)).difference(land_all)
    open_sea = sea.buffer(-OPEN_KM).buffer(OPEN_KM)
    open_sea_deg = transform(deg, open_sea.buffer(0.6))
    feats, coast_feats, band_parts = [], [], []
    for name, geom in sorted(states.items()):
        coastal = name in COASTAL_STATES
        g_km = transform(km, geom)
        props = {"name": name, "coastal": coastal, "area_km2": round(g_km.area)}
        if coastal:
            others = unary_union([g for n, g in land_others.items() if n != name] + [nbr_union])
            # boundary not shared with any other land polygon = sea coast 
            coast = geom.boundary.difference(others.buffer(0.005)).intersection(open_sea_deg)
            # drop tiny slivers (< 1 km) left from boundary mismatches
            parts = [p for p in getattr(coast, "geoms", [coast]) if transform(km, p).length >= 1.0]
            coast = unary_union(parts) if parts else coast
            length = transform(km, coast).length if parts else 0.0
            props["coastline_km"] = round(length, 1)
            if parts:
                coast_feats.append({"type": "Feature", "properties": {"name": name, "coastline_km": round(length, 1)},
                                    "geometry": mapping(coast.simplify(0.001))})
                band = transform(deg, transform(km, coast).buffer(BAND_KM))
                band_parts.append((name, band))
        feats.append({"type": "Feature", "properties": props, "geometry": mapping(geom.simplify(0.003, preserve_topology=True))})

    cities = [{"type": "Feature", "properties": {"name": n, "state": s},
               "geometry": mapping(Point(lon, lat))} for n, s, lat, lon in CITIES]
    for n, s, lat, lon in CITIES:
        assert states[s].buffer(0.05).contains(Point(lon, lat)), f"{n} not in {s}"

    os.makedirs(OUT, exist_ok=True)
    def dump(name, features):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            json.dump({"type": "FeatureCollection", "features": features}, fh, separators=(",", ":"))
        print(f"wrote {name}: {len(features)} features, {os.path.getsize(os.path.join(OUT, name)) // 1024} KB")
    dump("states.geojson", feats)
    dump("coastline.geojson", coast_feats)
    dump("coast_band.geojson", [{"type": "Feature", "properties": {"name": n},
                                 "geometry": mapping(b.simplify(0.002))} for n, b in band_parts])
    dump("cities.geojson", cities)
    for f in feats:
        p = f["properties"]
        if p["coastal"]:
            print(f"  {p['name']:<12} area {p['area_km2']:>6} km²  coastline {p['coastline_km']:>6} km")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="inspired-anchor-469608-i7")
    main(ap.parse_args().project)
