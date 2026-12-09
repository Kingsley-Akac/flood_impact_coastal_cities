# Nigeria Coastal Observatory

Static, client-side dashboard for the generated coastal geography and satellite
summaries. The page reads CSV and GeoJSON files from `dashboard/data/`; no
backend or API key is required.

## Run locally

From the project root:

```powershell
python -m http.server 8000 --directory dashboard
```

Open `http://localhost:8000`. Serve the directory over HTTP rather than opening
`index.html` directly, since browsers restrict local-file data requests.

## Publish on GitHub Pages

The workflow in `.github/workflows/deploy-dashboard.yml` publishes only this
directory. Before the first deployment, the repository owner must open
Settings → Pages and select **GitHub Actions** as the build and deployment
source. Push to `main` to deploy; the workflow can also be started manually
from the Actions tab (Actions → Deploy coastal dashboard → Run workflow),
including after the first-time Pages setup. The public site URL is shown in
the workflow deployment output. For this repository, the expected URL is
https://kingsley-akac.github.io/flood_impact_coastal_cities/.

The shared page is static and public. It uses OpenStreetMap tiles and loads
Leaflet, Chart.js, and fonts from public CDNs, so those services must be
reachable in the viewer's browser.

## Data notes

- Flood extent is the calibrated annual estimate from `flood_annual.csv`;
  blank values mean there is no reliable estimate for that region-year.
- The shoreline panel shows water area within the coastal strip. It is not a
  transect-based shoreline position or a measured erosion rate.
- The 2016 Sentinel-2 shoreline row is blank because only three scenes were
  available for the study area.
- Land-cover and flood-exposure charts cover 2016–2026. Flood exposure is an
  area estimate, not a population or damage estimate.
- Flood projections for 2030, 2035 and 2040 come from `flood_projection.csv`,
  built by `python pipeline/projection.py` from `flood_annual.csv`. Each is a
  Theil–Sen trend fitted to the 2016–2026 Sentinel-1 years only, with an 80%
  bootstrap range; trends are labelled rising/falling only when a Mann–Kendall
  test gives p < 0.10. They extend recent conditions and are not climate or
  sea-level scenarios. Rerun the script whenever `flood_annual.csv` changes.
