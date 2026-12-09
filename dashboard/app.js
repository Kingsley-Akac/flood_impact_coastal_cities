(() => {
  "use strict";

  const DATA = "./data/";
  const YEARS = Array.from({ length: 27 }, (_, index) => 2000 + index);
  const PROJECTION_YEARS = [2030, 2035, 2040];
  const STEPS = [...YEARS, ...PROJECTION_YEARS];
  const LAST_OBSERVED = YEARS[YEARS.length - 1];
  const PLAY_INTERVAL_MS = 750;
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
  let coastline = null;
  let currentYear = LAST_OBSERVED;
  let projections = new Map();
  let playTimer = null;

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

  function isProjected(year) {
    return year > LAST_OBSERVED;
  }

  function projectionRows(region) {
    return projections.get(`${region.kind}:${region.id}`) || [];
  }

  function projectionRow(region, year) {
    return projectionRows(region).find((row) => Number(row.year) === year) || null;
  }

  function floodValue(region, year) {
    if (isProjected(year)) return numeric(projectionRow(region, year)?.flood_km2);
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
    const year = currentYear;
    const share = floodShare(feature, year);
    let fillColor = "#1a2a2b";
    if (share != null) {
      if (share < 0.005) fillColor = "#315d49";
      else if (share < 0.015) fillColor = "#477a55";
      else if (share < 0.03) fillColor = "#9c7d37";
      else if (share < 0.06) fillColor = "#b86f3e";
      else fillColor = "#ae5747";
    }
    const projected = isProjected(year) && feature.properties.coastal;
    return {
      color: projected ? "#f0a178" : feature.properties.coastal ? "#82bcae" : "#45595a",
      weight: feature.properties.coastal ? 1.5 : 0.7,
      dashArray: projected ? "5 4" : null,
      fillColor,
      fillOpacity: projected ? 0.7 : 0.84,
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
        ? "Coastal state summary · drag or play the timeline to compare flood extent by year."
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
  }

  function setupTimeline() {
    // The track is scaled in calendar years so the 2026→2040 projection span
    // reads as the 14 years it is; dragging snaps to years that have values.
    const slider = document.querySelector("#year-slider");
    const first = STEPS[0];
    const span = STEPS[STEPS.length - 1] - first;
    slider.min = String(first);
    slider.max = String(STEPS[STEPS.length - 1]);
    slider.value = String(currentYear);
    slider.style.setProperty("--observed-end", `${((LAST_OBSERVED - first) / span) * 100}%`);
    const ticks = document.querySelector("#timeline-ticks");
    for (let year = first; year <= first + span; year += 5) {
      const tick = document.createElement("span");
      tick.textContent = String(year);
      tick.style.left = `${((year - first) / span) * 100}%`;
      if (isProjected(year)) tick.className = "projected";
      ticks.append(tick);
    }
    slider.addEventListener("input", () => {
      stopPlayback();
      const value = Number(slider.value);
      const nearest = STEPS.reduce((best, year) => (Math.abs(year - value) < Math.abs(best - value) ? year : best));
      setYear(nearest);
    });
    document.querySelector("#play-button").addEventListener("click", () => {
      if (playTimer) stopPlayback();
      else startPlayback();
    });
  }

  function setYear(year) {
    currentYear = year;
    const projected = isProjected(year);
    document.querySelector("#year-slider").value = String(year);
    document.querySelector("#year-label").textContent = String(year);
    const badge = document.querySelector("#year-badge");
    badge.textContent = projected ? "Projected" : "Observed";
    badge.className = `year-badge ${projected ? "projected" : "observed"}`;
    document.querySelector("#projection-banner").hidden = !projected;
    styleMap();
    refreshOpenTooltips();
    renderYearMetric();
    if (charts.flood) charts.flood.update("none");
  }

  function startPlayback() {
    const button = document.querySelector("#play-button");
    button.classList.add("playing");
    button.setAttribute("aria-label", "Pause timeline");
    let index = STEPS.indexOf(currentYear);
    if (index >= STEPS.length - 1) index = -1; // restart from 2000 when at the end
    const tick = () => {
      index += 1;
      setYear(STEPS[index]);
      if (index >= STEPS.length - 1) stopPlayback();
    };
    tick();
    playTimer = window.setInterval(tick, PLAY_INTERVAL_MS);
  }

  function stopPlayback() {
    if (playTimer) window.clearInterval(playTimer);
    playTimer = null;
    const button = document.querySelector("#play-button");
    button.classList.remove("playing");
    button.setAttribute("aria-label", "Play timeline from 2000");
  }

  const HOVER_OPTIONS = { sticky: true, direction: "top", offset: [0, -12], className: "hover-card", opacity: 1 };

  function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  function signed(value, digits = 1) {
    return `${value > 0 ? "+" : ""}${fmt(value, digits)}`;
  }

  // Rows shared by state and city hover cards: flood in the timeline year,
  // 2016–2026 trend, 2030 outlook and built-up change.
  function floodRows(region, area) {
    const value = floodValue(region, currentYear);
    const projected = isProjected(currentYear);
    const rows = [];
    let flood = value == null ? "No estimate" : `${fmt(value)} km²`;
    if (value != null && area) flood += ` · ${fmt((100 * value) / area, 2)}%`;
    rows.push([`Flood extent ${currentYear}${projected ? " (proj.)" : ""}`, flood]);
    if (projected) {
      const row = projectionRow(region, currentYear);
      if (row) rows.push(["80% range", `${fmt(numeric(row.low_km2))}–${fmt(numeric(row.high_km2))} km²`]);
    }
    const proj = projectionRows(region);
    if (proj.length) {
      const trend = proj[0].trend;
      const cls = trend === "rising" ? "up" : trend === "falling" ? "down" : "flat";
      rows.push(["Trend 2016–2026", `<span class="${cls}">${signed(numeric(proj[0].slope_km2_per_yr), 2)} km²/yr · ${trend}</span>`]);
      if (!projected) rows.push(["2030 outlook", `${fmt(numeric(proj[0].flood_km2))} km²`]);
    }
    const built = records.lulcSummary.get(`${region.kind}:${region.id}`)?.find((row) => row.class_name === "built");
    if (built) rows.push([`Built-up ${built.baseline_year}–${built.latest_year}`, `${signed(numeric(built.change_km2))} km²`]);
    return rows;
  }

  function card(title, kind, rows, hint) {
    const body = rows.map(([label, value]) => `<dt>${escapeHtml(label)}</dt><dd>${value}</dd>`).join("");
    return `<h4>${escapeHtml(title)}</h4><div class="kind">${escapeHtml(kind)}</div>`
      + (rows.length ? `<dl>${body}</dl>` : "")
      + `<div class="hint">${escapeHtml(hint)}</div>`;
  }

  function stateCard(feature) {
    const { name, coastal } = feature.properties;
    const area = stateAreas.get(name);
    if (!coastal) {
      return card(name, "STATE", [["Area", `${fmt(area, 0)} km²`]], "Outside the coastal study area");
    }
    const region = { id: name, kind: "state" };
    const rows = floodRows(region, area);
    const coast = numeric(records.shoreSummary.get(`state:${name}`)?.[0]?.coastline_km);
    if (coast) rows.push(["Open-sea coastline", `${fmt(coast)} km`]);
    rows.push(["State area", `${fmt(area, 0)} km²`]);
    const cities = allCities.filter((c) => c.properties.state === name).map((c) => c.properties.name);
    if (cities.length) rows.push(["Cities tracked", `<span class="wrap">${escapeHtml(cities.join(", "))}</span>`]);
    return card(name, "COASTAL STATE", rows, "Click for charts and full details");
  }

  function cityCard(feature) {
    const { name, state } = feature.properties;
    const rows = floodRows({ id: name, kind: "city" }, Math.PI * 10 * 10);
    return card(name, `COASTAL CITY · ${state.toUpperCase()} STATE`, rows, "Within a 10 km radius · click for full details");
  }

  function refreshOpenTooltips() {
    for (const group of [stateLayer, cityLayer]) {
      group?.eachLayer((layer) => {
        if (layer.isTooltipOpen()) layer.getTooltip().update();
      });
    }
  }

  function setupMap() {
    const map = L.map("map", { zoomControl: true, scrollWheelZoom: false, zoomSnap: 0.25, zoomDelta: 0.5 });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 12,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    stateLayer = L.geoJSON({ type: "FeatureCollection", features: allStates }, {
      style: mapStyle,
      onEachFeature: (feature, layer) => {
        const name = feature.properties.name;
        layer.bindTooltip(() => stateCard(feature), HOVER_OPTIONS);
        layer.on("click", () => selectRegion(name, "state"));
        layer.on("mouseover", () => {
          // No bringToFront(): re-ordering the hovered SVG path makes browsers
          // drop its mouseout, which leaves stale tooltips open.
          layer.setStyle({ weight: feature.properties.coastal ? 3 : 1.5, color: "#e7f0ef" });
        });
        layer.on("mouseout", () => stateLayer.resetStyle(layer));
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
        layer.bindTooltip(() => cityCard(feature), HOVER_OPTIONS);
        layer.on("click", () => selectRegion(feature.properties.name, "city"));
      },
    }).addTo(map);
    // Frame the coastal region, not the whole country: fit to the eight
    // coastal states (whole, so none is cut off) plus the coastline and cities,
    // and keep panning/zooming out near that area.
    const coastLayer = coastline
      ? L.geoJSON(coastline, { interactive: false, style: { color: "#7fd3e6", weight: 2, opacity: 0.85 } }).addTo(map)
      : null;
    const focus = cityLayer.getBounds();
    if (coastLayer) focus.extend(coastLayer.getBounds());
    stateLayer.eachLayer((layer) => {
      if (layer.feature.properties.coastal) focus.extend(layer.getBounds());
    });
    if (focus.isValid()) {
      const fit = () => map.fitBounds(focus, { padding: [16, 16] });
      fit();
      map.setMinZoom(Math.max(map.getZoom() - 0.5, 5));
      map.setMaxBounds(focus.pad(0.25));
      const ResetControl = L.Control.extend({
        options: { position: "topleft" },
        onAdd() {
          const bar = L.DomUtil.create("div", "leaflet-bar");
          const link = L.DomUtil.create("a", "reset-view", bar);
          link.href = "#";
          link.title = "Reset view to the coast";
          link.setAttribute("role", "button");
          link.setAttribute("aria-label", "Reset view to the coast");
          link.innerHTML = "&#8962;";
          L.DomEvent.on(link, "click", (event) => { L.DomEvent.preventDefault(event); fit(); });
          L.DomEvent.disableClickPropagation(bar);
          return bar;
        },
      });
      map.addControl(new ResetControl());
    }
    return map;
  }

  // Vertical line on the flood chart at the timeline's current year.
  const yearMarker = {
    id: "yearMarker",
    afterDatasetsDraw(chart) {
      const scale = chart.scales.x;
      if (!chart.data.datasets.length || scale.type !== "linear") return;
      const x = scale.getPixelForValue(currentYear);
      const { ctx, chartArea } = chart;
      ctx.save();
      ctx.strokeStyle = isProjected(currentYear) ? "#f0a178" : "#e7f0ef";
      ctx.globalAlpha = 0.55;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(x, chartArea.top);
      ctx.lineTo(x, chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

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
    const data = YEARS.map((year) => ({ x: year, y: floodValue(selected, year) }));
    const sources = YEARS.map((year) => values.get(year)?.source || "No estimate");
    const proj = projectionRows(selected);
    const datasets = [{
      label: "Observed",
      data,
      borderColor: "#62c5b8",
      backgroundColor: "rgba(98,197,184,.16)",
      fill: "origin",
      spanGaps: false,
      pointBackgroundColor: data.map((point, index) => point.y == null ? "#587174" : sources[index] === "s1" ? "#62c5b8" : "#a1b4b6"),
    }];
    if (proj.length) {
      // Projections start from the fitted trend value at the last observed year.
      const start = { x: LAST_OBSERVED, y: numeric(proj[0].baseline_km2) };
      const line = (column) => [start, ...proj.map((row) => ({ x: Number(row.year), y: numeric(row[column]) }))];
      datasets.push(
        { label: "_low", data: line("low_km2"), borderColor: "transparent", pointRadius: 0, fill: false },
        { label: "80% range", data: line("high_km2"), borderColor: "transparent", backgroundColor: "rgba(240,161,120,.18)", pointRadius: 0, fill: "-1" },
        { label: "Projection", data: line("flood_km2"), borderColor: "#f0a178", borderDash: [5, 4], backgroundColor: "#f0a178", pointRadius: [0, 3, 3, 3], fill: false },
      );
    }
    charts.flood.data = { datasets };
    const options = lineOptions({
      tooltip: {
        label(context) {
          const value = context.parsed.y;
          const label = context.dataset.label;
          if (label === "Projection") {
            const row = proj[context.dataIndex - 1];
            return `Projected ${fmt(value)} km² (80% range ${fmt(numeric(row.low_km2))}–${fmt(numeric(row.high_km2))})`;
          }
          return value == null ? "No reliable estimate" : `${fmt(value)} km² · ${sources[context.dataIndex]}`;
        },
      },
    });
    options.interaction = { intersect: false, mode: "nearest", axis: "x" };
    // Hide the band edges and the projection's anchor point from tooltips.
    options.plugins.tooltip.filter = (item) => !["_low", "80% range"].includes(item.dataset.label)
      && !(item.dataset.label === "Projection" && item.dataIndex === 0);
    options.plugins.legend.labels.filter = (item) => !item.text.startsWith("_");
    options.scales.x = {
      type: "linear", min: 2000, max: 2040, grid: { display: false },
      ticks: { stepSize: 5, color: "#a1b4b6", font: { size: 9 }, callback: (value) => String(value) },
    };
    charts.flood.options = options;
    charts.flood.update();
    const latest = latestValid(rows, "flood_km2");
    document.querySelector("#flood-note").textContent = latest
      ? "Gaps are years without a reliable estimate. Teal points are Sentinel-1 radar, grey points earlier calibrated sources. The orange band is the 80% projection range."
      : "No reliable annual estimates are available for this region.";
    renderYearMetric();
    renderTrendMetric();
  }

  function fmt(value, digits = 1) {
    return value == null ? "—" : Number(value).toLocaleString(undefined, { maximumFractionDigits: digits });
  }

  function renderYearMetric() {
    document.querySelector("#metric-flood-label").textContent = String(currentYear);
    const value = floodValue(selected, currentYear);
    const note = document.querySelector("#metric-flood-year");
    document.querySelector("#metric-flood").textContent = formatKm2(value);
    if (isProjected(currentYear)) {
      const row = projectionRow(selected, currentYear);
      note.textContent = row
        ? `Projected · 80% range ${fmt(numeric(row.low_km2))}–${fmt(numeric(row.high_km2))} km²`
        : "No projection for this region";
    } else {
      const row = floodByYear.get(`${currentYear}:${selected.kind}:${selected.id}`);
      note.textContent = row && value != null
        ? `Observed · ${row.source} · ${row.calibration_status.replaceAll("_", " ")}`
        : "No reliable estimate for this year";
    }
  }

  function trendText(row) {
    const slope = numeric(row.slope_km2_per_yr);
    const pct = numeric(row.pct_per_yr);
    return `${slope >= 0 ? "+" : ""}${fmt(slope, 2)} km²/yr (${pct >= 0 ? "+" : ""}${fmt(pct)}%/yr)`;
  }

  function renderTrendMetric() {
    const proj = projectionRows(selected);
    const strong = document.querySelector("#metric-trend");
    const note = document.querySelector("#metric-trend-note");
    if (!proj.length) {
      strong.textContent = "No projection";
      note.textContent = "Too few reliable radar years to fit a trend";
      return;
    }
    const row = proj[0];
    strong.textContent = `${row.trend[0].toUpperCase()}${row.trend.slice(1)} · ${trendText(row)}`;
    note.textContent = proj.map((r) => `${r.year}: ${fmt(numeric(r.flood_km2))} km² (${fmt(numeric(r.low_km2))}–${fmt(numeric(r.high_km2))})`).join(" · ")
      + ` · Mann–Kendall p ${numeric(row.p_value) < 0.001 ? "< 0.001" : `= ${fmt(numeric(row.p_value), 3)}`}`;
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
      states, cities, coastlineData, floodRows, shorelineRows, shorelineSummary,
      lulcRows, lulcSummary, impactRows, projectionData,
    ] = await Promise.all([
      loadJson("states.geojson"),
      loadJson("cities.geojson"),
      loadJson("coastline.geojson"),
      loadCsv("flood_annual.csv"),
      loadCsv("shoreline_annual.csv"),
      loadCsv("shoreline_summary.csv"),
      loadCsv("lulc_annual.csv"),
      loadCsv("lulc_summary.csv"),
      loadCsv("flood_impact_annual.csv"),
      loadCsv("flood_projection.csv"),
    ]);

    allStates = states.features;
    allCities = cities.features;
    coastline = coastlineData;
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
    projections = byRegion(projectionData);
    for (const rows of projections.values()) rows.sort((a, b) => Number(a.year) - Number(b.year));
    populateSelectors();
    setupTimeline();
    setupMap();
    charts.flood = emptyChart("flood-chart", "No flood observations");
    charts.flood.config.plugins.push(yearMarker);
    charts.shore = emptyChart("shore-chart", "No coastal water observations");
    charts.lulc = emptyChart("lulc-chart", "No land-cover observations");
    charts.impact = emptyChart("impact-chart", "No flood exposure observations");
    // Read a shared ?region= link before selectRegion rewrites the URL.
    const shared = new URLSearchParams(location.search).get("region");
    if (shared) {
      const [kind, ...id] = shared.split(":");
      if (["state", "city"].includes(kind) && records.flood.has(`${kind}:${id.join(":")}`)) {
        selected = { id: id.join(":"), kind };
      }
    }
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
  }

  function showError(error) {
    console.error(error);
    document.querySelector("#region-description").textContent =
      `Dashboard data could not be loaded: ${error.message}`;
    document.querySelector("#region-name").textContent = "Data unavailable";
  }

  start().catch(showError);
})();
