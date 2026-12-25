/* AI Business Ops SPA shell: session, role-aware navigation, hash router, global search, notifications, theme. */
(function () {
  "use strict";
  const { api, ui, charts } = window.OpsPilot;
  const pages = window.OpsPilot.pages || {};
  const { el, icon, fmt } = ui;

  const NAV = [
    { section: "Overview" },
    { key: "dashboard", label: "Executive Dashboard", icon: "grid" },
    { key: "agents", label: "AI Agent Control", icon: "cpu", perm: "agents:read" },
    { section: "Intelligence" },
    { key: "emails", label: "Email Intelligence", icon: "mail", perm: "emails:read" },
    { key: "documents", label: "Document Intelligence", icon: "file", perm: "documents:read" },
    { section: "Operations" },
    { key: "tasks", label: "Task Management", icon: "tasks" },
    { key: "workflows", label: "Workflow Automation", icon: "zap", perm: "workflows:read" },
    { key: "approvals", label: "Approval Center", icon: "shield", perm: "approvals:read" },
    { section: "Insights" },
    { key: "reports", label: "Business Reports", icon: "chart", perm: "reports:read" },
    { key: "logs", label: "Activity Logs", icon: "activity", perm: "logs:read" },
    { key: "settings", label: "Settings", icon: "sliders" },
  ];

  const state = { user: null, permissions: new Set(), cleanup: null, route: null, timers: [] };
  const pageRoot = document.getElementById("page");

  const ctx = {
    get user() { return state.user; },
    can: (perm) => state.permissions.has(perm),
    navigate(hash) { if (location.hash === hash) render(); else location.hash = hash; },
    setParams(params, replace = true) {
      const qs = new URLSearchParams(params).toString();
      const hash = `#/${state.route}${qs ? "?" + qs : ""}`;
      if (replace) history.replaceState(null, "", hash); else location.hash = hash;
    },
    refreshCounts: () => refreshCounts(),
    setUser(user) { state.user = { ...state.user, ...user }; renderUserChip(); },
  };
  window.OpsPilot.ctx = ctx;

  // ------------------------------------------------------------------ navigation
  function renderNav() {
    const nav = document.getElementById("nav");
    ui.clear(nav);
    let pendingSection = null;
    NAV.forEach((item) => {
      if (item.section) { pendingSection = item.section; return; }
      if (item.perm && !ctx.can(item.perm)) return;
      if (pendingSection) { nav.appendChild(el("div", { class: "nav-section", text: pendingSection })); pendingSection = null; }
      const link = el("a", { href: `#/${item.key}`, dataset: { key: item.key } }, icon(item.icon), el("span", { text: item.label }));
      if (item.key === "approvals") link.appendChild(el("span", { class: "nav-badge", id: "nav-approvals", hidden: true }));
      link.addEventListener("click", () => document.getElementById("sidebar").classList.remove("open"));
      nav.appendChild(link);
    });
  }

  function highlightNav(key) {
    document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.key === key));
  }

  // ------------------------------------------------------------------ topbar
  function buildTopbar() {
    const bar = document.getElementById("topbar");
    ui.clear(bar);
    const menuBtn = el("button", { class: "icon-btn menu-toggle", "aria-label": "Open menu",
      onClick: () => document.getElementById("sidebar").classList.toggle("open") }, icon("menu"));

    // global search
    const input = el("input", { type: "search", placeholder: "Search tasks, emails, documents, workflows…  (press /)",
      "aria-label": "Global search", autocomplete: "off" });
    const results = el("div", { class: "search-results", hidden: true, role: "listbox" });
    const search = el("div", { class: "search" }, icon("search"), input, results);
    let activeIndex = -1;
    const runSearch = ui.debounce(async () => {
      const q = input.value.trim();
      if (q.length < 2) { results.hidden = true; return; }
      try {
        const data = await api.get("/search", { q });
        ui.clear(results);
        activeIndex = -1;
        if (!data.total) {
          results.appendChild(el("div", { class: "search-item faint", text: `No results for “${q}”` }));
        } else {
          Object.entries(data.results).forEach(([group, items]) => {
            if (!items.length) return;
            results.appendChild(el("div", { class: "search-group", text: group }));
            items.forEach((item) => results.appendChild(el("a", { class: "search-item", href: item.link, role: "option",
              onClick: () => { results.hidden = true; input.value = ""; } },
            el("span", { text: item.title }), el("small", { text: item.subtitle || "" }))));
          });
        }
        results.hidden = false;
      } catch (e) { ui.handleError(e); }
    }, 250);
    input.addEventListener("input", runSearch);
    input.addEventListener("keydown", (e) => {
      const items = Array.from(results.querySelectorAll("a.search-item"));
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!items.length) return;
        activeIndex = (activeIndex + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((it, i) => it.classList.toggle("active", i === activeIndex));
      } else if (e.key === "Enter" && activeIndex >= 0 && items[activeIndex]) {
        items[activeIndex].click();
        location.hash = items[activeIndex].getAttribute("href");
      } else if (e.key === "Escape") { results.hidden = true; }
    });
    document.addEventListener("click", (e) => { if (!search.contains(e.target)) results.hidden = true; });
    document.addEventListener("keydown", (e) => {
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) { e.preventDefault(); input.focus(); }
    });

    const themeBtn = el("button", { class: "icon-btn", "aria-label": "Toggle dark mode", title: "Toggle dark mode", onClick: toggleTheme });
    const paintTheme = () => { ui.clear(themeBtn); themeBtn.appendChild(icon(document.documentElement.dataset.theme === "dark" ? "sun" : "moon")); };
    paintTheme();
    themeBtn.paint = paintTheme;

    const notifWrap = el("div", { style: { position: "relative" } });
    const bell = el("button", { class: "icon-btn", "aria-label": "Notifications", title: "Notifications" }, icon("bell"),
      el("span", { class: "count", id: "notif-count", hidden: true }));
    notifWrap.appendChild(bell);
    bell.addEventListener("click", (e) => { e.stopPropagation(); toggleNotifications(notifWrap); });

    const userWrap = el("div", { style: { position: "relative" } });
    const chip = el("button", { class: "user-chip", id: "user-chip", "aria-label": "Account menu" });
    userWrap.appendChild(chip);
    chip.addEventListener("click", (e) => { e.stopPropagation(); toggleUserMenu(userWrap); });

    bar.append(menuBtn, search, el("div", { class: "topbar-actions" }, themeBtn, notifWrap, userWrap));
    state.themeBtn = themeBtn;
    renderUserChip();
  }

  function renderUserChip() {
    const chip = document.getElementById("user-chip");
    if (!chip || !state.user) return;
    ui.clear(chip);
    chip.append(el("span", { class: "avatar", text: ui.initials(state.user.full_name) }),
      el("span", { class: "meta" }, el("span", { class: "strong small", text: state.user.full_name }), el("small", { text: state.user.role })));
  }

  function toggleTheme() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("opspilot.theme", next);
    if (state.themeBtn) state.themeBtn.paint();
    charts.rerenderAll();
  }

  function closePopovers() { document.querySelectorAll(".popover").forEach((p) => p.remove()); }
  document.addEventListener("click", (e) => { if (!e.target.closest(".popover")) closePopovers(); });

  function toggleUserMenu(wrap) {
    const existing = wrap.querySelector(".popover");
    closePopovers();
    if (existing) return;
    const u = state.user;
    const pop = el("div", { class: "popover", style: { width: "260px" } },
      el("div", { class: "popover-head" }, el("div", null, el("div", { class: "strong", text: u.full_name }),
        el("div", { class: "faint small", text: u.email }), el("div", { class: "mt-8" }, ui.badge(u.role, "accent")))),
      el("div", { class: "menu-list" },
        el("a", { href: "#/settings?tab=profile", onClick: closePopovers }, icon("user"), "Profile & password"),
        el("button", { type: "button", onClick: () => { closePopovers(); toggleTheme(); } }, icon("moon"), "Toggle dark mode"),
        el("button", { type: "button", onClick: logout }, icon("logout"), "Sign out")));
    wrap.appendChild(pop);
  }

  async function toggleNotifications(wrap) {
    const existing = wrap.querySelector(".popover");
    closePopovers();
    if (existing) return;
    const body = el("div", { class: "popover-body" }, ui.loading());
    const markAll = el("button", { class: "btn ghost xs", type: "button" }, "Mark all read");
    const pop = el("div", { class: "popover" },
      el("div", { class: "popover-head" }, el("h3", { text: "Notifications" }), markAll), body,
      el("div", { class: "popover-foot" }, el("span", { class: "faint small", text: "Updates from agents, workflows and teammates" })));
    pop.addEventListener("click", (e) => e.stopPropagation());
    wrap.appendChild(pop);
    markAll.addEventListener("click", () => ui.busy(markAll, async () => {
      await api.post("/notifications/read-all");
      await loadNotifications(body);
      refreshCounts();
    }));
    await loadNotifications(body);
  }

  async function loadNotifications(body) {
    try {
      const data = await api.get("/notifications", { page_size: 20 });
      ui.clear(body);
      if (!data.items.length) { body.appendChild(ui.empty("You're all caught up", "New alerts and assignments appear here.", "bell")); return; }
      data.items.forEach((n) => {
        const kindIcon = { warning: "alert", error: "alert", success: "check" }[n.type] || "info";
        const remove = el("button", { class: "icon-btn remove", "aria-label": "Delete notification", title: "Delete" }, icon("x"));
        const item = el("div", { class: `notif ${n.is_read ? "" : "unread"}`, tabindex: 0 },
          el("span", { class: `badge ${n.type === "error" ? "critical" : n.type === "warning" ? "warn" : n.type === "success" ? "good" : "accent"}`,
            style: { width: "28px", height: "28px", padding: 0, justifyContent: "center", borderRadius: "8px" } }, icon(kindIcon)),
          el("div", { class: "body" }, el("div", { class: "title", text: n.title }), n.message ? el("div", { class: "msg", text: n.message }) : null,
            el("time", { text: fmt.relative(n.created_at) })), remove);
        const open = async () => {
          if (!n.is_read) { try { await api.post(`/notifications/${n.id}/read`); } catch (e) { /* non-blocking */ } }
          closePopovers();
          refreshCounts();
          if (n.link) ctx.navigate(n.link);
        };
        item.addEventListener("click", (e) => { if (!e.target.closest(".remove")) open(); });
        item.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
        remove.addEventListener("click", async () => {
          try { await api.del(`/notifications/${n.id}`); item.remove(); refreshCounts(); } catch (e) { ui.handleError(e); }
        });
        body.appendChild(item);
      });
    } catch (e) {
      ui.clear(body);
      body.appendChild(el("div", { class: "card-pad faint small", text: e.message }));
    }
  }

  async function refreshCounts() {
    try {
      const { unread } = await api.get("/notifications/unread-count");
      const badge = document.getElementById("notif-count");
      if (badge) { badge.textContent = unread > 99 ? "99+" : String(unread); badge.hidden = !unread; }
    } catch (e) { /* ignore transient errors */ }
    if (ctx.can("approvals:decide")) {
      try {
        const stats = await api.get("/approvals/stats");
        const badge = document.getElementById("nav-approvals");
        if (badge) { badge.textContent = String(stats.pending); badge.hidden = !stats.pending; }
      } catch (e) { /* ignore */ }
    }
  }

  async function renderSidebarFooter() {
    const footer = document.getElementById("sidebar-footer");
    ui.clear(footer);
    if (!ctx.can("agents:read")) { footer.appendChild(el("span", { text: "AI Business Ops v1.0" })); return; }
    try {
      const status = await api.get("/agents/ai/status");
      const live = status.provider !== "mock";
      footer.append(el("div", { class: "ai-mode" }, el("span", { class: `dot ${live ? "good" : "accent"}` }),
        el("span", null, el("span", { class: "strong", text: live ? `AI: ${fmt.humanize(status.provider)}` : "AI: Mock mode" }),
          el("div", { class: "faint", text: live ? status.model : "Offline heuristic engine" }))));
    } catch (e) {
      footer.appendChild(el("span", { text: "AI Business Ops v1.0" }));
    }
  }

  async function logout() {
    api.clearSession();
    location.href = "index.html";
  }

  // ------------------------------------------------------------------ router
  function parseRoute() {
    const raw = location.hash.replace(/^#\/?/, "");
    const [path, query] = raw.split("?");
    return { page: path || "dashboard", params: new URLSearchParams(query || "") };
  }

  function allowed(key) {
    const item = NAV.find((n) => n.key === key);
    return item && (!item.perm || ctx.can(item.perm));
  }

  async function render() {
    let { page, params } = parseRoute();
    if (!pages[page] || !allowed(page)) {
      if (pages[page] && !allowed(page)) ui.toast("You do not have access to that page.", "warning");
      history.replaceState(null, "", "#/dashboard");
      page = "dashboard";
      params = new URLSearchParams();
    }
    if (typeof state.cleanup === "function") { try { state.cleanup(); } catch (e) { console.error(e); } }
    state.cleanup = null;
    charts.destroyAll();
    ui.closeAllLayers();
    closePopovers();
    state.route = page;
    highlightNav(page);
    const item = NAV.find((n) => n.key === page);
    document.title = `${item ? item.label : "AI Business Ops"} · AI Business Ops`;
    ui.clear(pageRoot);
    pageRoot.appendChild(ui.loading());
    window.scrollTo(0, 0);
    try {
      const container = el("div");
      const cleanup = await pages[page].render(container, params, ctx);
      if (state.route !== page) return; // navigated away while loading
      ui.clear(pageRoot);
      pageRoot.appendChild(container);
      state.cleanup = cleanup;
      if (pages[page].afterMount) pages[page].afterMount(container, params, ctx);
    } catch (e) {
      ui.clear(pageRoot);
      pageRoot.appendChild(el("div", { class: "card card-pad" }, ui.empty("This page could not be loaded", e.message, "alert"),
        el("div", { class: "row", style: { justifyContent: "center" } }, ui.button("Try again", { iconName: "refresh", onClick: render }))));
      console.error(e);
    }
  }

  async function init() {
    try {
      state.user = await api.get("/auth/me");
    } catch (e) {
      if (e.status !== 401) {
        ui.clear(pageRoot);
        pageRoot.appendChild(el("div", { class: "card card-pad" }, ui.empty("Cannot reach AI Business Ops", e.message, "alert")));
      }
      return;
    }
    state.permissions = new Set(state.user.permissions || []);
    renderNav();
    buildTopbar();
    renderSidebarFooter();
    refreshCounts();
    state.timers.push(setInterval(refreshCounts, 30000));
    window.addEventListener("hashchange", render);
    if (!location.hash) history.replaceState(null, "", "#/dashboard");
    render();
  }

  init();
})();
