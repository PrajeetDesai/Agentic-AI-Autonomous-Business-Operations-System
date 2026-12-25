/* AI Business Ops charts: validated palette, theme-aware Chart.js configs, HTML legends, crosshair, table views. */
(function () {
  "use strict";
  const { el, icon, clear, fmt } = window.OpsPilot.ui;

  // Reference palette (validated): categorical slots in fixed order, an ordinal blue ramp (validated --ordinal
  // in both modes), and the reserved status palette. Dark values are selected steps, not an automatic flip.
  const PALETTE = {
    light: {
      series: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
      ordinal: ["#84b9f3", "#338ced", "#1b64be", "#0e3d7e"],
      surface: "#ffffff", grid: "#e7e7e7", axis: "#c2c2c2", text: "#191919", text2: "#666666",
      tooltipBorder: "rgba(11,11,11,0.10)",
    },
    dark: {
      series: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
      ordinal: ["#1757ac", "#2370cd", "#338ced", "#6aabf1"],
      surface: "#191919", grid: "#303030", axis: "#474747", text: "#efefef", text2: "#9c9c9c",
      tooltipBorder: "rgba(255,255,255,0.10)",
    },
  };
  const STATUS = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d" };
  const FONT = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';

  function mode() { return document.documentElement.dataset.theme === "dark" ? "dark" : "light"; }
  function theme() { return PALETTE[mode()]; }

  function hexToRgba(hex, alpha) {
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
  }

  // Vertical hairline that snaps to the hovered X position (line charts).
  const crosshair = {
    id: "opsCrosshair",
    afterDatasetsDraw(chart) {
      const active = chart.tooltip && chart.tooltip.getActiveElements ? chart.tooltip.getActiveElements() : [];
      if (!active.length || chart.config.type !== "line") return;
      const { ctx, chartArea } = chart;
      const x = active[0].element.x;
      ctx.save();
      ctx.strokeStyle = theme().axis;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x, chartArea.top);
      ctx.lineTo(x, chartArea.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  // Value at the bar tip / column cap for single-series bar charts (text ink, never the series color).
  const valueLabels = {
    id: "opsValueLabels",
    afterDatasetsDraw(chart, _args, opts) {
      if (!opts || !opts.enabled) return;
      const { ctx } = chart;
      const horizontal = chart.options.indexAxis === "y";
      ctx.save();
      ctx.font = `600 11px ${FONT}`;
      ctx.fillStyle = theme().text2;
      chart.data.datasets.forEach((ds, di) => {
        const meta = chart.getDatasetMeta(di);
        if (meta.hidden) return;
        meta.data.forEach((bar, i) => {
          const raw = ds.data[i];
          if (raw === null || raw === undefined || raw === 0 && !opts.showZero) return;
          const text = opts.format ? opts.format(raw) : String(raw);
          if (horizontal) {
            ctx.textAlign = "left"; ctx.textBaseline = "middle";
            ctx.fillText(text, bar.x + 6, bar.y);
          } else {
            ctx.textAlign = "center"; ctx.textBaseline = "bottom";
            ctx.fillText(text, bar.x, bar.y - 4);
          }
        });
      });
      ctx.restore();
    },
  };

  if (window.Chart) {
    window.Chart.register(crosshair, valueLabels);
  }

  function baseOptions(t, { horizontal = false, percent = false, stacked = false, max } = {}) {
    const valueAxis = {
      beginAtZero: true,
      max,
      grace: horizontal ? "12%" : "8%",
      grid: { color: t.grid, lineWidth: 1, drawTicks: false },
      border: { display: false },
      ticks: { color: t.text2, font: { family: FONT, size: 11 }, padding: 8, precision: percent ? undefined : 0,
        callback: (v) => percent ? `${v}%` : (Math.abs(v) >= 10000 ? fmt.compact(v) : v.toLocaleString()) },
      stacked,
    };
    const categoryAxis = {
      grid: { display: false },
      border: { color: t.axis },
      ticks: { color: t.text2, font: { family: FONT, size: 11 }, autoSkip: true, maxRotation: 0 },
      stacked,
    };
    return {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 250 },
      indexAxis: horizontal ? "y" : "x",
      layout: { padding: { top: horizontal ? 0 : 16, right: horizontal ? 28 : 4 } },
      scales: horizontal ? { x: valueAxis, y: categoryAxis } : { x: categoryAxis, y: valueAxis },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: t.surface, titleColor: t.text2, bodyColor: t.text, borderColor: t.tooltipBorder, borderWidth: 1,
          padding: 10, cornerRadius: 8, titleFont: { family: FONT, size: 11, weight: "500" },
          bodyFont: { family: FONT, size: 12, weight: "600" }, boxWidth: 12, boxHeight: 2, boxPadding: 6, usePointStyle: false,
          callbacks: {
            label(ctx) {
              const v = ctx.parsed[horizontal ? "x" : "y"];
              const value = percent ? `${v}%` : (v === null ? "—" : v.toLocaleString());
              return ` ${value}  ${ctx.dataset.label || ""}`;
            },
          },
        },
        opsValueLabels: { enabled: false },
      },
    };
  }

  function barDataset(label, data, color, extra) {
    return Object.assign({
      label, data, backgroundColor: color, hoverBackgroundColor: hexToRgba(color, 0.82), borderRadius: 4, borderSkipped: "start",
      maxBarThickness: 24, categoryPercentage: 0.72, barPercentage: 0.9,
    }, extra || {});
  }

  function lineDataset(label, data, color, extra) {
    return Object.assign({
      label, data, borderColor: color, backgroundColor: hexToRgba(color, 0.10), borderWidth: 2, cubicInterpolationMode: "monotone",
      pointRadius: 0, pointHoverRadius: 5, pointHoverBorderWidth: 2, pointHoverBorderColor: theme().surface,
      pointHoverBackgroundColor: color, borderCapStyle: "round", borderJoinStyle: "round", fill: false,
    }, extra || {});
  }

  // ------------------------------------------------------------------ registry (re-render on theme change)
  const registry = new Set();

  function destroyAll() {
    registry.forEach((entry) => { if (entry.chart) entry.chart.destroy(); });
    registry.clear();
  }

  function renderEntry(entry) {
    if (entry.chart) { entry.chart.destroy(); entry.chart = null; }
    if (!window.Chart || !entry.canvas.isConnected) return;
    const config = entry.build(theme(), PALETTE[mode()]);
    if (!config) return;
    entry.chart = new window.Chart(entry.canvas, config);
    if (entry.legendNode) renderLegend(entry.legendNode, config);
  }

  function rerenderAll() {
    registry.forEach((entry) => {
      if (!entry.canvas.isConnected) { if (entry.chart) entry.chart.destroy(); registry.delete(entry); return; }
      renderEntry(entry);
      if (entry.tableVisible && entry.refreshTable) entry.refreshTable();
    });
  }

  function renderLegend(node, config) {
    clear(node);
    const datasets = config.data.datasets;
    if (datasets.length < 2) { node.hidden = true; return; }
    node.hidden = false;
    datasets.forEach((ds) => {
      const color = ds.borderColor && config.type === "line" ? ds.borderColor : ds.backgroundColor;
      const key = config.type === "line"
        ? el("span", { class: "line-key", style: { background: color } })
        : el("span", { class: "swatch", style: { background: color } });
      node.appendChild(el("span", { class: "key" }, key, ds.label));
    });
  }

  function tableFromConfig(config, valueFormat) {
    const labels = config.data.labels || [];
    const datasets = config.data.datasets;
    const head = el("tr", null, el("th", { text: "" }), datasets.map((d) => el("th", { class: "num", text: d.label || "Value" })));
    const body = labels.map((label, i) => el("tr", null, el("td", { text: String(label) }),
      datasets.map((d) => el("td", { class: "num", text: d.data[i] === null || d.data[i] === undefined ? "—"
        : valueFormat ? valueFormat(d.data[i]) : Number(d.data[i]).toLocaleString() }))));
    return el("table", { class: "table" }, el("thead", null, head), el("tbody", null, body));
  }

  /**
   * A chart card: title, subtitle, HTML legend, canvas and a "Table" toggle so values never depend on hover.
   * build(theme, palette) must return a Chart.js config (or null for an empty state).
   */
  function card({ title, subtitle, build, height = "", emptyText = "No data for this period yet", valueFormat, className = "" }) {
    const canvas = el("canvas", { role: "img", "aria-label": title });
    const box = el("div", { class: `chart-box ${height}` }, canvas);
    const legendNode = el("div", { class: "chart-legend", hidden: true });
    const tableNode = el("div", { class: "chart-table", hidden: true });
    const entry = { canvas, build, legendNode, chart: null, tableVisible: false };
    const toggle = el("button", { class: "btn ghost xs", type: "button", title: "Show the values as a table" }, icon("list"), "Table");
    entry.refreshTable = () => {
      const config = build(theme(), PALETTE[mode()]);
      clear(tableNode);
      tableNode.appendChild(config ? tableFromConfig(config, valueFormat) : el("p", { class: "faint small", text: emptyText }));
    };
    toggle.addEventListener("click", () => {
      entry.tableVisible = !entry.tableVisible;
      box.hidden = entry.tableVisible;
      tableNode.hidden = !entry.tableVisible;
      clear(toggle);
      toggle.append(icon(entry.tableVisible ? "chart" : "list"), entry.tableVisible ? "Chart" : "Table");
      if (entry.tableVisible) entry.refreshTable();
    });
    const node = el("div", { class: `card chart-card ${className}` },
      el("div", { class: "card-head" }, el("div", null, el("h3", { text: title }), subtitle ? el("p", { text: subtitle }) : null), toggle),
      el("div", { class: "card-body" }, legendNode, box, tableNode));

    const probe = build(theme(), PALETTE[mode()]);
    if (!probe) {
      clear(box);
      box.appendChild(el("div", { class: "chart-empty", text: emptyText }));
      toggle.hidden = true;
      return node;
    }
    registry.add(entry);
    let attempts = 0;
    const mount = () => {
      if (canvas.isConnected) renderEntry(entry);
      else if (attempts++ < 600) requestAnimationFrame(mount);
      else registry.delete(entry);
    };
    requestAnimationFrame(mount);
    return node;
  }

  function hasData(values) { return values && values.some((v) => Number(v) > 0); }

  // ------------------------------------------------------------------ ready-made chart builders
  function line(labels, series) {
    return (t, p) => {
      if (!series.some((s) => hasData(s.data))) return null;
      return {
        type: "line",
        data: { labels, datasets: series.map((s, i) => lineDataset(s.label, s.data, p.series[s.slot ?? i])) },
        options: Object.assign(baseOptions(t), { interaction: { mode: "index", intersect: false } }),
      };
    };
  }

  function bars(labels, series, { horizontal = false, percent = false, colors, values = false, max } = {}) {
    return (t, p) => {
      if (!series.some((s) => hasData(s.data))) return null;
      const datasets = series.map((s, i) => {
        let color = s.color || p.series[s.slot ?? i];
        if (s.status) color = STATUS[s.status];
        const ds = barDataset(s.label, s.data, colors ? colors(p) : color);
        if (colors) ds.hoverBackgroundColor = colors(p).map((c) => hexToRgba(c, 0.82));
        return ds;
      });
      const options = baseOptions(t, { horizontal, percent, max });
      options.plugins.opsValueLabels = { enabled: values && series.length === 1, format: percent ? (v) => `${v}%` : (v) => v.toLocaleString() };
      if (series.length === 1) options.interaction = { mode: "nearest", intersect: true };
      else options.interaction = { mode: "index", intersect: false, axis: horizontal ? "y" : "x" };
      return { type: "bar", data: { labels, datasets }, options };
    };
  }

  window.OpsPilot.charts = { card, line, bars, destroyAll, rerenderAll, PALETTE, STATUS, theme, mode };
})();
