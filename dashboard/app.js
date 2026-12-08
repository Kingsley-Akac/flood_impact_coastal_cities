(() => {
  "use strict";

  const DATA = "./data/";
  const YEARS = Array.from({ length: 27 }, (_, index) => 2000 + index);
  const LAND_COVER = {
    water: "#3988a8",
    trees: "#397b55",
    grass: "#a6c85b",
    flooded_vegetation: "#5e9d91",
    crops: "#e7bb55",
    shrub_and_scrub: "#b1a66b",
    built: "#d77661",
    bare: "#c5a17d",
    snow_and_ice: "#aabac7",
  };
  const stateAreas = new Map();
  const records = {};
  const charts = {};
  let stateLayer;
  let cityLayer;
  let selected = { id: "Lagos", kind: "state" };
  let floodByYear = new Map();
  let allStates = [];
  let allCities = [];

  function parseCsv(text) {
    const lines = text.trim().split(/\r?\n/);
    if (!lines.length || !lines[0]) return [];
    const parseLine = (line) => {
      const cells = [];
      let value = "";
      let quoted = false;
      for (let i = 0; i < line.length; i += 1) {
        const char = line[i];
        if (char === '"') {
          if (quoted && line[i + 1] === '"') {
            value += '"';
            i += 1;
          } else {
            quoted = !quoted;
          }
        } else if (char === "," && !quoted) {
          cells.push(value);
          value = "";
        } else {
          value += char;
        }
      }
      cells.push(value);
      return cells;
    };
    const headers = parseLine(lines.shift());
    return lines.filter(Boolean).map((line) => {
      const values = parseLine(line);
      return Object.fromEntries(headers.map((header, index) => [header, values[index] ?? ""]));
    });
  }

  async function loadCsv(filename) {
    const response = await fetch(`${DATA}${filename}`, { cache: "no-cache" });
    if (!response.ok) throw new Error(`Could not load ${filename} (${response.status})`);
    return parseCsv(await response.text());
  }

  async function loadJson(filename) {
    const response = await fetch(`${DATA}${filename}`, { cache: "no-cache" });
    if (!response.ok) throw new Error(`Could not load ${filename} (${response.status})`);
    return response.json();
  }

  function byRegion(rows) {
    const result = new Map();
    for (const row of rows) {
      const key = `${row.kind}:${row.id}`;
      if (!result.has(key)) result.set(key, []);
      result.get(key).push(row);
    }
    return result;
  }

  function numeric(value) {
    if (value === "" || value == null) return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function regionKey(region = selected) {
    return `${region.kind}:${region.id}`;
  }

  function regionRows(name, region = selected) {
    return records[name].get(regionKey(region)) || [];
  }

  function byYear(rows) {
    return new Map(rows.map((row) => [Number(row.year), row]));
  }

  function formatKm2(value) {
    return value == null ? "No data" : `${Number(value).toLocaleString(undefined, { maximumFractionDigits: 1 })} km²`;
  }

  function latestValid(rows, column) {
    return [...rows].reverse().find((row) => numeric(row[column]) != null) || null;
  }

  function floodValue(region, year) {
    const row = floodByYear.get(`${year}:${region.kind}:${region.id}`);
    return row ? numeric(row.flood_km2) : null;
  }

  function floodShare(feature, year) {
    if (!feature.properties.coastal) return null;
    const area = stateAreas.get(feature.properties.name);
    const value = floodValue({ id: feature.properties.name, kind: "state" }, year);
    return area && value != null ? value / area : null;
  }

  function mapStyle(feature) {
    const year = Number(document.querySelector("#map-year").value);
    const share = floodShare(feature, year);
    let fillColor = "#1a2a2b";
    if (share != null) {
      if (share < 0.005) fillColor = "#315d49";
      else if (share < 0.015) fillColor = "#477a55";
      else if (share < 0.03) fillColor = "#9c7d37";
      else if (share < 0.06) fillColor = "#b86f3e";
      else fillColor = "#ae5747";
    }
    return {
      color: feature.properties.coastal ? "#82bcae" : "#45595a",
      weight: feature.properties.coastal ? 1.5 : 0.7,
      fillColor,
      fillOpacity: 0.84,
    };
  }

  function styleMap() {
    if (stateLayer) stateLayer.setStyle(mapStyle);
  }

  function selectRegion(id, kind) {
    selected = { id, kind };
    document.querySelector("#region-picker").value = `${kind}:${id}`;
    const url = new URL(location.href);
    url.searchParams.set("region", `${kind}:${id}`);
    history.replaceState(null, "", url);
    document.querySelector("#region-name").textContent = id;
    document.querySelector("#region-type").textContent = kind === "state" ? "COASTAL STATE" : "COASTAL CITY";
    const state = allStates.find((item) => item.properties.name === id);
    const coastal = kind === "city" || (state && state.properties.coastal);
    document.querySelector("#region-description").textContent = coastal
      ? kind === "state"
        ? "Coastal state summary · select a year on the map to compare mapped flood extent."
        : "City-area summary · city estimates use a 10 km analysis radius."
      : "This state is outside the coastal study area; no flood or shoreline series is available.";
    renderDetails();
  }

  function populateSelectors() {
    const picker = document.querySelector("#region-picker");
    const stateOptions = allStates
      .filter((feature) => feature.properties.coastal)
      .sort((a, b) => a.properties.name.localeCompare(b.properties.name))
      .map((feature) => ({ id: feature.properties.name, kind: "state" }));
    const cityOptions = allCities
      .slice()
      .sort((a, b) => a.properties.name.localeCompare(b.properties.name))
      .map((feature) => ({ id: feature.properties.name, kind: "city" }));
    for (const [label, options] of [["Coastal states", stateOptions], ["Cities", cityOptions]]) {
      const group = document.createElement("optgroup");
      group.label = label;
      for (const item of options) {
        const option = document.createElement("option");
        option.value = `${item.kind}:${item.id}`;
        option.textContent = item.id;
        group.append(option);
      }
      picker.append(group);
    }
    const mapYear = document.querySelector("#map-year");
    for (const year of YEARS) {
      const option = document.createElement("option");
      option.value = String(year);
      option.textContent = String(year);
      mapYear.append(option);
    }
    mapYear.value = "2026";
  }

  function setupMap() {
    const map = L.map("map", { zoomControl: true, scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 12,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    stateLayer = L.geoJSON({ type: "FeatureCollection", features: allStates }, {
      style: mapStyle,
      onEachFeature: (feature, layer) => {
        const name = feature.properties.name;
        const coastal = feature.properties.coastal;
        layer.bindTooltip(`${name}${coastal ? "" : " · outside coastal study area"}`);
        layer.on("click", () => selectRegion(name, "state"));
      },
    }).addTo(map);
    cityLayer = L.geoJSON({ type: "FeatureCollection", features: allCities }, {
      pointToLayer: (feature, latlng) => L.circleMarker(latlng, {
        radius: 5.5,
        className: "city-marker",
        fillColor: "#f0a178",
        fillOpacity: 1,
        color: "#e7f0ef",
        weight: 1.5,
      }),
      onEachFeature: (feature, layer) => {
        layer.bindTooltip(feature.properties.name);
        layer.on("click", () => selectRegion(feature.properties.name, "city"));
      },
    }).addTo(map);
    const bounds = stateLayer.getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [12, 12] });
    return map;
  }

  function emptyChart(canvasId, label) {
    const ctx = document.getElementById(canvasId);
    return new Chart(ctx, {
      type: "line",
      data: { labels: [], datasets: [] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: { enabled: true },
        },
        scales: {
          x: { grid: { display: false }, ticks: { maxTicksLimit: 7, color: "#a1b4b6", font: { size: 9 } } },
          y: { beginAtZero: true, grid: { color: "#2a3d40" }, ticks: { color: "#a1b4b6", font: { size: 9 } } },
        },
      },
      plugins: [{
        id: "emptyMessage",
        afterDraw(chart) {
          if (chart.data.datasets.length) return;
          const { ctx: context, chartArea } = chart;
          context.save();
          context.fillStyle = "#a1b4b6";
          context.font = "11px DM Sans, sans-serif";
          context.textAlign = "center";
          context.fillText(label, (chartArea.left + chartArea.right) / 2, (chartArea.top + chartArea.bottom) / 2);
          context.restore();
        },
      }],
    });
  }

  function lineOptions(extra = {}) {
    return {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { intersect: false, mode: "index" },
      plugins: {
        legend: { display: true, position: "bottom", labels: { boxWidth: 8, boxHeight: 8, usePointStyle: true, font: { size: 9 }, color: "#a1b4b6" } },
        tooltip: { callbacks: extra.tooltip || {} },
      },
      elements: { line: { tension: 0.28, borderWidth: 2 }, point: { radius: 1.5, hoverRadius: 4 } },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 7, color: "#a1b4b6", font: { size: 9 } } },
        y: { beginAtZero: true, grid: { color: "#2a3d40" }, ticks: { color: "#a1b4b6", font: { size: 9 } } },
      },
    };
  }

  function renderFloodChart() {
    const rows = regionRows("flood").sort((a, b) => Number(a.year) - Number(b.year));
    const values = byYear(rows);
    const data = YEARS.map((year) => floodValue(selected, year));
    const sources = YEARS.map((year) => values.get(year)?.source || "No estimate");
    charts.flood.data = {
      labels: YEARS,
      datasets: [{
        label: "Flood extent",
        data,
        borderColor: "#62c5b8",
        backgroundColor: "rgba(98,197,184,.16)",
        fill: true,
        spanGaps: false,
        pointBackgroundColor: data.map((value, index) => value == null ? "#587174" : sources[index] === "s1" ? "#62c5b8" : "#f0a178"),
      }],
    };
    charts.flood.options = lineOptions({
      tooltip: {
        label(context) {
          const value = context.parsed.y;
          return value == null ? "No reliable estimate" : `${value.toLocaleString()} km² · ${sources[context.dataIndex]}`;
        },
      },
    });
    charts.flood.update();
    const latest = latestValid(rows, "flood_km2");
    document.querySelector("#metric-flood").textContent = latest ? formatKm2(numeric(latest.flood_km2)) : "No data";
    document.querySelector("#metric-flood-year").textContent = latest
      ? `${latest.year} · ${latest.source} · ${latest.calibration_status.replaceAll("_", " ")}`
      : "No reliable estimate";
    document.querySelector("#flood-note").textContent = latest
      ? "Gaps are years without a reliable estimate. Point color identifies radar (teal) vs earlier sources (orange)."
      : "No reliable annual estimates are available for this region.";
  }

  function renderShoreChart() {
    const rows = regionRows("shore").sort((a, b) => Number(a.year) - Number(b.year));
    const values = byYear(rows);
    const years = Array.from({ length: 11 }, (_, i) => 2016 + i);
    charts.shore.data = {
      labels: years,
      datasets: [{
        label: "Coastal water area",
        data: years.map((year) => numeric(values.get(year)?.water_km2)),
        borderColor: "#76c3d6",
        backgroundColor: "rgba(118,195,214,.16)",
        fill: true,
        spanGaps: false,
      }],
    };
    charts.shore.options = lineOptions();
    charts.shore.update();
    const latest = latestValid(rows, "water_km2");
    document.querySelector("#metric-shore").textContent = latest ? formatKm2(numeric(latest.water_km2)) : "No data";
    const summary = records.shoreSummary.get(regionKey())?.[0];
    if (summary && summary.annual_change_km2 !== "") {
      document.querySelector("#metric-shore").title = `${summary.annual_change_km2} km²/yr trend in coastal water area`;
    }
  }

  function renderLulcChart() {
    const rows = regionRows("lulc").sort((a, b) => Number(a.year) - Number(b.year));
    const classes = ["water", "trees", "grass", "flooded_vegetation", "crops", "shrub_and_scrub", "built", "bare"];
    const years = Array.from({ length: 11 }, (_, i) => 2016 + i);
    charts.lulc.data = {
      labels: years,
      datasets: classes.map((name) => ({
        label: name.replaceAll("_", " "),
        data: years.map((year) => {
          const row = rows.find((item) => Number(item.year) === year && item.class_name === name);
          return numeric(row?.area_km2);
        }),
        borderColor: LAND_COVER[name],
        backgroundColor: LAND_COVER[name],
        borderWidth: 1.5,
        pointRadius: 0,
      })),
    };
    charts.lulc.options = lineOptions();
    charts.lulc.update();
    const built = records.lulcSummary.get(regionKey())?.find((row) => row.class_name === "built");
    document.querySelector("#metric-built").textContent = built
      ? `${Number(built.change_km2) > 0 ? "+" : ""}${Number(built.change_km2).toLocaleString(undefined, { maximumFractionDigits: 1 })} km²`
      : "No data";
    document.querySelector("#metric-built-years").textContent = built
      ? `${built.baseline_year}–${built.latest_year} · built-up class change`
      : "No land-cover summary";
  }

  function renderImpactChart() {
    const rows = regionRows("impact").sort((a, b) => Number(a.year) - Number(b.year));
    const classes = ["water", "flooded_vegetation", "trees", "built", "crops", "grass", "bare"];
    const years = Array.from({ length: 11 }, (_, i) => 2016 + i);
    charts.impact.data = {
      labels: years,
      datasets: classes.map((name) => ({
        label: name.replaceAll("_", " "),
        data: years.map((year) => {
          const row = rows.find((item) => Number(item.year) === year && item.class_name === name);
          return numeric(row?.flooded_area_km2);
        }),
        borderColor: LAND_COVER[name],
        backgroundColor: LAND_COVER[name],
        borderWidth: 1.5,
        pointRadius: 0,
      })),
    };
    charts.impact.options = lineOptions();
    charts.impact.update();
  }

  function renderDetails() {
    renderFloodChart();
    renderShoreChart();
    renderLulcChart();
    renderImpactChart();
    const summary = records.shoreSummary.get(regionKey())?.[0];
    document.querySelector("#metric-coast").textContent = summary && Number(summary.coastline_km) > 0
      ? `${Number(summary.coastline_km).toLocaleString()} km`
      : selected.kind === "state" ? "Not coastal" : "—";
    if (summary?.confidence === "low") {
      document.querySelector("#region-description").textContent += " Short open-sea coastline; treat shoreline indicators with caution.";
    }
  }

  async function start() {
    if (!window.L || !window.Chart) throw new Error("Map or chart library failed to load. Check your internet connection and reload.");
    const [
      states, cities, floodRows, shorelineRows, shorelineSummary,
      lulcRows, lulcSummary, impactRows,
    ] = await Promise.all([
      loadJson("states.geojson"),
      loadJson("cities.geojson"),
      loadCsv("flood_annual.csv"),
      loadCsv("shoreline_annual.csv"),
      loadCsv("shoreline_summary.csv"),
      loadCsv("lulc_annual.csv"),
      loadCsv("lulc_summary.csv"),
      loadCsv("flood_impact_annual.csv"),
    ]);

    allStates = states.features;
    allCities = cities.features;
    for (const feature of allStates) {
      stateAreas.set(feature.properties.name, numeric(feature.properties.area_km2));
    }
    floodByYear = new Map(floodRows.map((row) => [
      `${row.year}:${row.kind}:${row.id}`,
      row,
    ]));
    records.flood = byRegion(floodRows);
    records.shore = byRegion(shorelineRows);
    records.shoreSummary = byRegion(shorelineSummary);
    records.lulc = byRegion(lulcRows);
    records.lulcSummary = byRegion(lulcSummary);
    records.impact = byRegion(impactRows);
    populateSelectors();
    setupMap();
    charts.flood = emptyChart("flood-chart", "No flood observations");
    charts.shore = emptyChart("shore-chart", "No coastal water observations");
    charts.lulc = emptyChart("lulc-chart", "No land-cover observations");
    charts.impact = emptyChart("impact-chart", "No flood exposure observations");
    selectRegion(selected.id, selected.kind);

    document.querySelector("#region-picker").addEventListener("change", (event) => {
      const [kind, ...id] = event.target.value.split(":");
      selectRegion(id.join(":"), kind);
    });
    document.querySelector("#share-selection").addEventListener("click", async (event) => {
      try {
        await navigator.clipboard.writeText(location.href);
        event.currentTarget.textContent = "Copied!";
        window.setTimeout(() => { event.currentTarget.textContent = "Copy link"; }, 1600);
      } catch (error) {
        document.querySelector("#region-description").textContent =
          `Could not copy the share link: ${error.message}`;
      }
    });
    document.querySelector("#map-year").addEventListener("change", styleMap);
    const params = new URLSearchParams(location.search);
    const shared = params.get("region");
    if (shared) {
      const [kind, ...id] = shared.split(":");
      if (["state", "city"].includes(kind) && records.flood.has(`${kind}:${id.join(":")}`)) {
        selectRegion(id.join(":"), kind);
      }
    }
  }

  function showError(error) {
    console.error(error);
    document.querySelector("#region-description").textContent =
      `Dashboard data could not be loaded: ${error.message}`;
    document.querySelector("#region-name").textContent = "Data unavailable";
  }

  start().catch(showError);
})();
