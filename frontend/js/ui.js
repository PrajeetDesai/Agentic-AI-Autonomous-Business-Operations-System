/* AI Business Ops UI toolkit: safe DOM building, icons, formatting, badges, modals, drawers, toasts, tables. */
(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const ICONS = {
    grid: "M3 3h7v7H3z M14 3h7v7h-7z M14 14h7v7h-7z M3 14h7v7H3z",
    cpu: "M4 4h16v16H4z M9 9h6v6H9z M9 1v3 M15 1v3 M9 20v3 M15 20v3 M20 9h3 M20 14h3 M1 9h3 M1 14h3",
    mail: "M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z M22 6l-10 7L2 6",
    file: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z M14 2v6h6 M16 13H8 M16 17H8 M10 9H8",
    tasks: "M9 11l3 3L22 4 M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
    zap: "M13 2L3 14h9l-1 8 10-12h-9l1-8z",
    shield: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z M9 12l2 2 4-4",
    chart: "M12 20V10 M18 20V4 M6 20v-4",
    activity: "M22 12h-4l-3 9L9 3l-3 9H2",
    sliders: "M4 21v-7 M4 10V3 M12 21v-9 M12 8V3 M20 21v-5 M20 12V3 M1 14h6 M9 8h6 M17 16h6",
    search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M21 21l-4.35-4.35",
    bell: "M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9 M13.73 21a2 2 0 0 1-3.46 0",
    sun: "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10z M12 1v2 M12 21v2 M4.22 4.22l1.42 1.42 M18.36 18.36l1.42 1.42 M1 12h2 M21 12h2 M4.22 19.78l1.42-1.42 M18.36 5.64l1.42-1.42",
    moon: "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z",
    menu: "M3 12h18 M3 6h18 M3 18h18",
    x: "M18 6L6 18 M6 6l12 12",
    plus: "M12 5v14 M5 12h14",
    refresh: "M23 4v6h-6 M1 20v-6h6 M3.51 9a9 9 0 0 1 14.85-3.36L23 10 M1 14l4.64 4.36A9 9 0 0 0 20.49 15",
    play: "M5 3l14 9-14 9V3z",
    pause: "M6 4h4v16H6z M14 4h4v16h-4z",
    upload: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4 M17 8l-5-5-5 5 M12 3v12",
    download: "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4 M7 10l5 5 5-5 M12 15V3",
    trash: "M3 6h18 M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6 M10 11v6 M14 11v6 M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2",
    edit: "M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7 M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z",
    archive: "M21 8v13H3V8 M1 3h22v5H1z M10 12h4",
    send: "M22 2L11 13 M22 2l-7 20-4-9-9-4 20-7z",
    calendar: "M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M16 2v4 M8 2v4 M3 10h18",
    alert: "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z M12 9v4 M12 17h.01",
    check: "M20 6L9 17l-5-5",
    info: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 16v-4 M12 8h.01",
    user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
    users: "M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M23 21v-2a4 4 0 0 0-3-3.87 M16 3.13a4 4 0 0 1 0 7.75",
    logout: "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4 M16 17l5-5-5-5 M21 12H9",
    link: "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71 M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
    clock: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 6v6l4 2",
    eye: "M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
    retry: "M1 4v6h6 M3.51 15a9 9 0 1 0 2.13-9.36L1 10",
    stop: "M6 6h12v12H6z",
    building: "M3 21h18 M5 21V7l8-4v18 M19 21V11l-6-4 M9 9v.01 M9 12v.01 M9 15v.01 M9 18v.01",
    plug: "M12 22v-5 M9 8V2 M15 8V2 M18 8v5a6 6 0 0 1-12 0V8z",
    server: "M2 2h20v8H2z M2 14h20v8H2z M6 6h.01 M6 18h.01",
    sparkles: "M12 3l1.9 5.8L20 10.5l-5.6 2.3L12 19l-2.4-6.2L4 10.5l6.1-1.7z",
    inbox: "M22 12h-6l-2 3h-4l-2-3H2 M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z",
    layers: "M12 2L2 7l10 5 10-5-10-5z M2 17l10 5 10-5 M2 12l10 5 10-5",
    list: "M8 6h13 M8 12h13 M8 18h13 M3 6h.01 M3 12h.01 M3 18h.01",
    columns: "M3 3h7v18H3z M14 3h7v12h-7z",
    copy: "M20 9h-9a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2z M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1",
    lock: "M5 11h14v11H5z M7 11V7a5 5 0 0 1 10 0v4",
    trend: "M23 6l-9.5 9.5-5-5L1 18 M17 6h6v6",
    flag: "M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z M4 22v-7",
    gauge: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z M12 12l4-4",
    git: "M6 3v12 M18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M18 9a9 9 0 0 1-9 9",
  };

  function icon(name, cls) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", "icon" + (cls ? " " + cls : ""));
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", ICONS[name] || ICONS.info);
    svg.appendChild(path);
    return svg;
  }

  /** Build an element. Text is always inserted with textContent / text nodes (never innerHTML). */
  function el(tag, props, ...children) {
    const node = document.createElement(tag);
    if (props) {
      Object.entries(props).forEach(([key, value]) => {
        if (value === undefined || value === null || value === false) return;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
        else if (key === "dataset") Object.assign(node.dataset, value);
        else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2).toLowerCase(), value);
        else if (key === "value") node.value = value;
        else if (key === "checked" || key === "disabled" || key === "selected" || key === "multiple" || key === "required") node[key] = Boolean(value);
        else node.setAttribute(key, value === true ? "" : String(value));
      });
    }
    append(node, children);
    return node;
  }

  function append(node, children) {
    children.flat(Infinity).forEach((child) => {
      if (child === null || child === undefined || child === false) return;
      node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
    });
    return node;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }

  // ------------------------------------------------------------------ formatting
  function parseDate(value) {
    if (!value) return null;
    if (value instanceof Date) return value;
    let text = String(value);
    if (/^\d{4}-\d{2}-\d{2}$/.test(text)) text += "T00:00:00";
    else if (/T\d{2}:\d{2}/.test(text) && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(text)) text += "Z";
    const date = new Date(text);
    return isNaN(date.getTime()) ? null : date;
  }
  const fmt = {
    date(value) {
      const d = parseDate(value);
      return d ? d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "—";
    },
    dateTime(value) {
      const d = parseDate(value);
      return d ? d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
    },
    relative(value) {
      const d = parseDate(value);
      if (!d) return "—";
      const diff = (d.getTime() - Date.now()) / 1000;
      const abs = Math.abs(diff);
      const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
      if (abs < 45) return rtf.format(Math.round(diff), "second");
      if (abs < 2700) return rtf.format(Math.round(diff / 60), "minute");
      if (abs < 79200) return rtf.format(Math.round(diff / 3600), "hour");
      if (abs < 2592000) return rtf.format(Math.round(diff / 86400), "day");
      return fmt.date(d);
    },
    number(value) { return value === null || value === undefined ? "—" : Number(value).toLocaleString(); },
    compact(value) {
      if (value === null || value === undefined) return "—";
      return Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 }).format(value);
    },
    pct(value) { return value === null || value === undefined ? "—" : `${Number(value).toFixed(Number(value) % 1 ? 1 : 0)}%`; },
    duration(ms) {
      if (ms === null || ms === undefined) return "—";
      if (ms < 1000) return `${Math.round(ms)} ms`;
      if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`;
      return `${Math.floor(ms / 60000)}m ${Math.round((ms % 60000) / 1000)}s`;
    },
    bytes(n) {
      if (!n && n !== 0) return "—";
      if (n < 1024) return `${n} B`;
      if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
      return `${(n / 1048576).toFixed(1)} MB`;
    },
    humanize(text) {
      if (!text) return "";
      const s = String(text).replace(/[_.]/g, " ").replace(/\b(hr|ai|api|csv|pdf|kpi|sla|url)\b/gi, (w) => w.toUpperCase());
      return s.charAt(0).toUpperCase() + s.slice(1);
    },
    toLocalInput(value) {
      const d = parseDate(value);
      if (!d) return "";
      const pad = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    },
    fromLocalInput(value) {
      if (!value) return null;
      const d = new Date(value);
      return isNaN(d.getTime()) ? null : d.toISOString();
    },
  };

  function initials(name) {
    return (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("");
  }

  // ------------------------------------------------------------------ badges
  const VARIANTS = {
    priority: { low: "", medium: "accent", high: "serious", critical: "critical" },
    task: { todo: "", in_progress: "accent", review: "warn", done: "good", cancelled: "outline" },
    run: { pending: "", running: "accent", waiting_approval: "warn", paused: "warn", retrying: "serious",
      completed: "good", failed: "critical", cancelled: "outline" },
    approval: { pending: "warn", approved: "good", rejected: "critical", cancelled: "outline" },
    agent: { idle: "good", running: "accent", paused: "warn", error: "critical" },
    email: { new: "accent", processing: "accent", processed: "good", replied: "good", archived: "outline", failed: "critical" },
    document: { uploaded: "accent", processing: "accent", processed: "good", failed: "critical" },
    risk: { low: "", medium: "warn", high: "critical" },
    log: { success: "good", failed: "critical", skipped: "warn", info: "" },
    integration: { connected: "good", disconnected: "", error: "critical" },
  };
  const LABELS = { in_progress: "In progress", waiting_approval: "Awaiting approval", idle: "Ready" };

  function badge(text, variant, withDot) {
    return el("span", { class: `badge ${variant || ""}` }, withDot ? el("span", { class: "dot", style: { background: "currentColor" } }) : null,
      LABELS[text] || fmt.humanize(text));
  }
  function statusBadge(kind, value) { return badge(value || "unknown", (VARIANTS[kind] || {})[value] || "", true); }

  // ------------------------------------------------------------------ toasts
  function toastRoot() {
    let root = document.querySelector(".toasts");
    if (!root) { root = el("div", { class: "toasts", role: "status", "aria-live": "polite" }); document.body.appendChild(root); }
    return root;
  }
  function toast(message, type = "info", timeout = 4500) {
    const iconName = { success: "check", error: "alert", warning: "alert", info: "info" }[type] || "info";
    const node = el("div", { class: `toast ${type}` }, icon(iconName), el("div", { class: "msg", text: message }));
    const close = el("button", { "aria-label": "Dismiss", onClick: () => node.remove() }, icon("x"));
    node.appendChild(close);
    toastRoot().appendChild(node);
    if (timeout) setTimeout(() => node.remove(), timeout);
  }
  function handleError(err, fallback) {
    console.error(err);
    toast((err && err.message) || fallback || "Something went wrong", "error", 7000);
  }

  // ------------------------------------------------------------------ modal / confirm / drawer
  const openLayers = [];
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && openLayers.length) openLayers[openLayers.length - 1].close();
  });

  function modal({ title, body, size, actions = [], onClose, subtitle }) {
    const previous = document.activeElement;
    const overlay = el("div", { class: "overlay" });
    const box = el("div", { class: `modal ${size || ""}`, role: "dialog", "aria-modal": "true", "aria-label": title });
    const layer = {
      close() {
        overlay.remove();
        const i = openLayers.indexOf(layer);
        if (i >= 0) openLayers.splice(i, 1);
        if (onClose) onClose();
        if (previous && previous.focus) previous.focus();
      },
    };
    const head = el("div", { class: "modal-head" },
      el("div", null, el("h2", { text: title }), subtitle ? el("p", { class: "muted small", text: subtitle }) : null),
      el("button", { class: "icon-btn", "aria-label": "Close", onClick: () => layer.close() }, icon("x")));
    const bodyNode = el("div", { class: "modal-body" }, body);
    box.append(head, bodyNode);
    if (actions.length) {
      const foot = el("div", { class: "modal-foot" });
      actions.forEach((action) => {
        const btn = el("button", { class: `btn ${action.variant || ""}`, type: "button" }, action.icon ? icon(action.icon) : null, action.label);
        btn.addEventListener("click", async () => {
          if (!action.onClick) { layer.close(); return; }
          const result = await busy(btn, () => action.onClick(layer));
          if (result !== false) layer.close();
        });
        foot.appendChild(btn);
      });
      box.appendChild(foot);
    }
    overlay.appendChild(box);
    overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) layer.close(); });
    document.body.appendChild(overlay);
    openLayers.push(layer);
    const focusable = box.querySelector("input, select, textarea, button.primary");
    if (focusable) setTimeout(() => focusable.focus(), 30);
    layer.el = box;
    layer.body = bodyNode;
    return layer;
  }

  function confirmDialog({ title, message, confirmLabel = "Confirm", danger = false }) {
    return new Promise((resolve) => {
      let decided = false;
      modal({
        title,
        body: el("p", { class: "muted", text: message }),
        onClose: () => { if (!decided) resolve(false); },
        actions: [
          { label: "Cancel", variant: "ghost" },
          { label: confirmLabel, variant: danger ? "danger" : "primary", onClick: () => { decided = true; resolve(true); } },
        ],
      });
    });
  }

  function promptDialog({ title, label, placeholder = "", required = false, confirmLabel = "Submit", multiline = true, variant = "primary" }) {
    return new Promise((resolve) => {
      let decided = false;
      const input = multiline ? el("textarea", { placeholder, rows: 3 }) : el("input", { placeholder });
      const error = el("div", { class: "error", hidden: true });
      modal({
        title,
        body: el("div", { class: "field" }, el("label", { text: label }), input, error),
        onClose: () => { if (!decided) resolve(null); },
        actions: [
          { label: "Cancel", variant: "ghost" },
          {
            label: confirmLabel, variant,
            onClick: () => {
              const value = input.value.trim();
              if (required && !value) { error.textContent = "This field is required"; error.hidden = false; return false; }
              decided = true;
              resolve(value);
              return true;
            },
          },
        ],
      });
    });
  }

  function drawer({ title, subtitle, body, footer, onClose }) {
    const overlay = el("div", { class: "drawer-overlay" });
    const panel = el("aside", { class: "drawer", role: "dialog", "aria-modal": "true", "aria-label": title });
    const titleNode = el("h2", { class: "wrap-anywhere", text: title });
    const subtitleNode = el("div", { class: "muted small" }, subtitle || "");
    const bodyNode = el("div", { class: "drawer-body" }, body);
    const footNode = el("div", { class: "drawer-foot" }, footer || []);
    if (!footer) footNode.hidden = true;
    const layer = {
      close() {
        overlay.remove(); panel.remove();
        const i = openLayers.indexOf(layer);
        if (i >= 0) openLayers.splice(i, 1);
        if (onClose) onClose();
      },
      setTitle(text, sub) { titleNode.textContent = text; clear(subtitleNode); append(subtitleNode, [sub || ""]); },
      setBody(node) { clear(bodyNode); append(bodyNode, [node]); },
      setFooter(nodes) { clear(footNode); append(footNode, [nodes]); footNode.hidden = !nodes || (Array.isArray(nodes) && !nodes.length); },
      body: bodyNode,
    };
    panel.append(el("div", { class: "drawer-head" },
      el("div", { style: { minWidth: 0 } }, titleNode, subtitleNode),
      el("button", { class: "icon-btn", "aria-label": "Close", onClick: () => layer.close() }, icon("x"))), bodyNode, footNode);
    overlay.addEventListener("click", () => layer.close());
    document.body.append(overlay, panel);
    openLayers.push(layer);
    return layer;
  }

  function closeAllLayers() { [...openLayers].reverse().forEach((l) => l.close()); }

  /** Disable a button and show a spinner while an async action runs. Returns the action's result. */
  async function busy(button, fn) {
    if (!button) return fn();
    const original = Array.from(button.childNodes);
    button.disabled = true;
    clear(button);
    button.append(el("span", { class: "spinner" }), el("span", { text: "Working…" }));
    try {
      return await fn();
    } catch (err) {
      handleError(err);
      return false;
    } finally {
      if (button.isConnected) {
        clear(button);
        original.forEach((n) => button.appendChild(n));
        button.disabled = false;
      }
    }
  }

  // ------------------------------------------------------------------ building blocks
  function empty(title, text, iconName = "inbox") {
    return el("div", { class: "empty" }, icon(iconName), el("h3", { text: title }), text ? el("p", { class: "small", text }) : null);
  }
  function loading(text = "Loading…") {
    return el("div", { class: "loading-block" }, el("span", { class: "spinner" }), el("span", { text }));
  }
  function debounce(fn, wait = 300) {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), wait); };
  }
  function field(label, control, hint, cls) {
    const id = control.id || `f-${Math.random().toString(36).slice(2, 9)}`;
    control.id = id;
    return el("div", { class: `field ${cls || ""}` }, el("label", { for: id, text: label }), control,
      hint ? el("div", { class: "hint", text: hint }) : null);
  }
  function select(options, value, attrs) {
    const node = el("select", attrs || null);
    options.forEach((opt) => {
      const o = typeof opt === "object" ? opt : { value: opt, label: fmt.humanize(opt) };
      node.appendChild(el("option", { value: o.value, text: o.label }));
    });
    if (value !== undefined && value !== null) node.value = String(value);
    return node;
  }
  function switchControl(checked, onChange, label, disabled) {
    const input = el("input", { type: "checkbox", checked, disabled });
    if (onChange) input.addEventListener("change", () => onChange(input.checked, input));
    return el("label", { class: "switch" }, input, el("span", { class: "track" }), label ? el("span", { class: "small", text: label }) : null);
  }
  function kv(pairs) {
    const dl = el("dl", { class: "kv" });
    pairs.filter(Boolean).forEach(([k, v]) => {
      dl.append(el("dt", { text: k }), el("dd", null, v === null || v === undefined || v === "" ? "—" : v));
    });
    return dl;
  }
  function json(value) { return el("pre", { text: JSON.stringify(value, null, 2) }); }

  function tabs(items, active, onChange) {
    const bar = el("div", { class: "tabs", role: "tablist" });
    items.forEach((item) => {
      const btn = el("button", { role: "tab", class: item.key === active ? "active" : "", "aria-selected": String(item.key === active) },
        item.label, item.count !== undefined && item.count !== null ? el("span", { class: "count", text: String(item.count) }) : null);
      btn.addEventListener("click", () => {
        bar.querySelectorAll("button").forEach((b) => { b.classList.remove("active"); b.setAttribute("aria-selected", "false"); });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        onChange(item.key);
      });
      bar.appendChild(btn);
    });
    return bar;
  }

  function pagination({ page, pageSize, total, onChange }) {
    const pages = Math.max(1, Math.ceil(total / pageSize));
    const from = total ? (page - 1) * pageSize + 1 : 0;
    const to = Math.min(total, page * pageSize);
    const prev = el("button", { class: "btn sm", disabled: page <= 1, onClick: () => onChange(page - 1) }, "Previous");
    const next = el("button", { class: "btn sm", disabled: page >= pages, onClick: () => onChange(page + 1) }, "Next");
    return el("div", { class: "pagination" },
      el("span", { class: "muted small", text: `Showing ${from}–${to} of ${total.toLocaleString()}` }),
      el("div", { class: "pages" }, prev, el("span", { class: "small muted", text: `Page ${page} of ${pages}` }), next));
  }

  /** columns: [{key, label, render(row), num, sortable, class}] */
  function table({ columns, rows, onRowClick, sort, onSort, emptyTitle = "Nothing to show", emptyText }) {
    if (!rows.length) return empty(emptyTitle, emptyText);
    const thead = el("thead", null, el("tr", null, columns.map((col) => {
      const th = el("th", { class: [col.num ? "num" : "", col.sortable ? "sortable" : "", col.class || ""].join(" "), scope: "col" }, col.label);
      if (col.sortable && onSort) {
        if (sort && sort.key === col.key) th.append(" ", sort.order === "asc" ? "↑" : "↓");
        th.addEventListener("click", () => onSort(col.key));
      }
      return th;
    })));
    const tbody = el("tbody");
    rows.forEach((row) => {
      const tr = el("tr", { class: onRowClick ? "clickable" : "" });
      columns.forEach((col) => {
        const value = col.render ? col.render(row) : row[col.key];
        tr.appendChild(el("td", { class: [col.num ? "num" : "", col.class || ""].join(" ") },
          value === null || value === undefined || value === "" ? "—" : value));
      });
      if (onRowClick) {
        tr.tabIndex = 0;
        tr.addEventListener("click", (e) => { if (!e.target.closest("button, a, input, select, label")) onRowClick(row); });
        tr.addEventListener("keydown", (e) => { if (e.key === "Enter") onRowClick(row); });
      }
      tbody.appendChild(tr);
    });
    return el("div", { class: "table-wrap" }, el("table", { class: "table" }, thead, tbody));
  }

  function kpi({ label, value, sub, subClass, href, iconName }) {
    const tag = href ? "a" : "div";
    return el(tag, { class: "card kpi", href },
      el("div", { class: "label", title: label }, iconName ? icon(iconName) : null, el("span", { class: "label-text", text: label })),
      el("div", { class: "value", text: value === null || value === undefined ? "—" : String(value) }),
      sub ? el("div", { class: `sub ${subClass || ""}`, text: sub }) : null);
  }

  function pageHead(title, subtitle, actions) {
    return el("div", { class: "page-head" },
      el("div", null, el("h1", { text: title }), subtitle ? el("p", { text: subtitle }) : null),
      el("div", { class: "page-actions" }, actions || []));
  }

  function button(label, { variant = "", iconName, onClick, size = "", title, disabled, type = "button" } = {}) {
    const btn = el("button", { class: `btn ${variant} ${size}`, type, title, disabled }, iconName ? icon(iconName) : null, label);
    if (onClick) btn.addEventListener("click", (e) => busy(btn, () => onClick(e, btn)));
    return btn;
  }

  function priorityScore(score) {
    const variant = score >= 80 ? "critical" : score >= 60 ? "serious" : score >= 35 ? "accent" : "";
    return el("span", { class: `badge ${variant}`, title: "Priority score (0–100)" }, String(score));
  }

  function dueLabel(iso, isOpen = true) {
    const d = parseDate(iso);
    if (!d) return el("span", { class: "faint", text: "No deadline" });
    const hours = (d.getTime() - Date.now()) / 3600000;
    const cls = isOpen && hours < 0 ? "due overdue" : isOpen && hours < 48 ? "due soon" : "due";
    return el("span", { class: cls, title: fmt.dateTime(iso) }, icon("clock"), " ", isOpen && hours < 0 ? `Overdue · ${fmt.date(iso)}` : fmt.date(iso));
  }

  function formValues(form) {
    const data = {};
    form.querySelectorAll("[name]").forEach((input) => {
      if (input.type === "checkbox") data[input.name] = input.checked;
      else data[input.name] = input.value;
    });
    return data;
  }

  window.OpsPilot = window.OpsPilot || {};
  window.OpsPilot.ui = {
    el, append, clear, icon, fmt, parseDate, initials, badge, statusBadge, VARIANTS, toast, handleError, modal,
    confirm: confirmDialog, prompt: promptDialog, drawer, closeAllLayers, busy, empty, loading, debounce, field,
    select, switchControl, kv, json, tabs, pagination, table, kpi, pageHead, button, priorityScore, dueLabel, formValues,
  };
})();
