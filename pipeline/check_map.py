"""Render a static check map of the stage-1 geography to pipeline/stage1_check.png."""
import json, os, matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
from shapely.geometry import shape
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L = lambda n: json.load(open(os.path.join(ROOT, "dashboard", "data", n + ".geojson")))["features"]
parts = lambda g: getattr(g, "geoms", [g])
fig, ax = plt.subplots(figsize=(14, 7.5))
for f in L("states"):
    g = shape(f["geometry"]); c = "#cfe3d4" if f["properties"]["coastal"] else "#eee"
    for p in parts(g): ax.fill(*p.exterior.xy, fc=c, ec="#777", lw=.5)
    if f["properties"]["coastal"]:
        q = g.representative_point(); ax.text(q.x, q.y, f["properties"]["name"], fontsize=9, ha="center", clip_on=True)
for f in L("coast_band"):
    for p in parts(shape(f["geometry"])): ax.fill(*p.exterior.xy, fc="#f4a26166", ec="none")
for f in L("coastline"):
    for p in parts(shape(f["geometry"])): ax.plot(*p.xy, c="#c0392b", lw=1.3)
for f in L("cities"):
    x, y = f["geometry"]["coordinates"]; ax.plot(x, y, "ko", ms=3); ax.text(x + .02, y + .02, f["properties"]["name"], fontsize=7, clip_on=True)
ax.set_xlim(2.6, 8.8); ax.set_ylim(4.1, 7.0); ax.set_aspect("equal")
plt.savefig(os.path.join(ROOT, "pipeline", "stage1_check.png"), dpi=110, bbox_inches="tight")
