/* Activity Logs: filterable audit trail of agent, workflow, user and system actions with CSV export. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const ACTOR_ICONS = { agent: "cpu", workflow: "zap", user: "user", system: "server", integration: "plug" };
  const LEVEL_VARIANT = { info: "", warning: "warn", error: "critical" };
  const ENTITY_ROUTES = { task: "tasks?task=", email: "emails?email=", document: "documents?document=", approval: "approvals?approval=",
    workflow: "workflows?workflow=", workflow_run: "workflows?tab=runs&run=", report: "reports?report=" };

  function entityLink(log) {
    if (!log.entity_type) return null;
    const route = ENTITY_ROUTES[log.entity_type];
    const text = `${fmt.humanize(log.entity_type)}${log.entity_id ? ` #${log.entity_id}` : ""}`;
    return route && log.entity_id ? el("a", { href: `#/${route}${log.entity_id}`, text }) : el("span", { text });
  }

  function openLog(log) {
    ui.drawer({
      title: fmt.humanize(log.action.replace(/\./g, " ")),
      subtitle: el("span", { class: "row" }, ui.statusBadge("log", log.status), log.level !== "info" ? ui.badge(log.level, LEVEL_VARIANT[log.level]) : null,
        el("span", { class: "faint small", text: fmt.dateTime(log.created_at) })),
      body: el("div", null,
        el("p", { class: "mb-16", text: log.message }),
        ui.kv([
          ["Actor", `${log.actor_name} (${fmt.humanize(log.actor_type)})`], ["Action", el("code", { text: log.action })],
          ["Agent", log.agent_key ? el("a", { href: "#/agents", text: fmt.humanize(log.agent_key) }) : null],
          ["Workflow run", log.workflow_run_id ? el("a", { href: `#/workflows?tab=runs&run=${log.workflow_run_id}`, text: `#${log.workflow_run_id}` }) : null],
          ["Entity", entityLink(log)], ["Duration", log.duration_ms !== null ? fmt.duration(log.duration_ms) : null], ["Log ID", String(log.id)],
        ]),
        Object.keys(log.details || {}).length ? el("div", null, el("div", { class: "section-title", text: "Details" }), ui.json(log.details)) : null),
    });
  }

  window.OpsPilot.pages.logs = {
    async render(container, params, ctx) {
      const facets = await api.get("/logs/facets");
      const state = {
        search: params.get("search") || "", actor_type: params.get("actor_type") || "", agent_key: params.get("agent") || "",
        status: params.get("status") || "", level: params.get("level") || "", days: params.get("days") || "7",
        workflow_run_id: params.get("workflow_run_id") || "", page: 1, live: false,
      };
      const body = el("div");
      const summary = el("span", { class: "small faint" });
      let timer = null;

      const query = () => ({ actor_type: state.actor_type, agent_key: state.agent_key, status: state.status, level: state.level,
        search: state.search.trim(), days: state.days, workflow_run_id: state.workflow_run_id });

      async function refresh() {
        body.classList.add("page-loading");
        try {
          const data = await api.get("/logs", { ...query(), page: state.page, page_size: 50 });
          summary.textContent = `${fmt.number(data.total)} entr${data.total === 1 ? "y" : "ies"}`;
          const card = el("div", { class: "card" }, ui.table({
            columns: [
              { key: "time", label: "Time", render: (l) => el("span", { class: "nowrap", title: fmt.dateTime(l.created_at), text: fmt.relative(l.created_at) }) },
              { key: "actor", label: "Actor", render: (l) => el("span", { class: "row nowrap" }, icon(ACTOR_ICONS[l.actor_type] || "info"), el("span", { text: l.actor_name })) },
              { key: "action", label: "Action", render: (l) => el("code", { class: "small", text: l.action }) },
              { key: "message", label: "Message", render: (l) => el("div", { style: { minWidth: "260px", maxWidth: "520px" } }, el("div", { class: "small wrap-anywhere", text: l.message }),
                l.workflow_run_id ? el("div", { class: "small faint", text: `Workflow run #${l.workflow_run_id}` }) : null) },
              { key: "status", label: "Status", render: (l) => el("span", { class: "row nowrap" }, ui.statusBadge("log", l.status),
                l.level !== "info" ? ui.badge(l.level, LEVEL_VARIANT[l.level]) : null) },
              { key: "duration", label: "Duration", num: true, render: (l) => l.duration_ms === null ? null : fmt.duration(l.duration_ms) },
            ],
            rows: data.items, onRowClick: openLog, emptyTitle: "No activity found", emptyText: "Try widening the time range or clearing filters.",
          }));
          if (data.total > data.page_size) card.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; refresh(); } }));
          ui.clear(body).appendChild(card);
        } catch (e) { ui.handleError(e); } finally { body.classList.remove("page-loading"); }
      }

      const reload = () => { state.page = 1; refresh(); };
      const search = el("input", { type: "search", class: "search-input", placeholder: "Search messages, actions, actors…", value: state.search, "aria-label": "Search logs" });
      search.addEventListener("input", ui.debounce(() => { state.search = search.value; reload(); }, 350));
      const bind = (node, key) => { node.addEventListener("change", () => { state[key] = node.value; reload(); }); return node; };
      const actorSel = bind(ui.select([{ value: "", label: "All actors" }, ...facets.actor_types], state.actor_type, { "aria-label": "Actor type" }), "actor_type");
      const agentSel = bind(ui.select([{ value: "", label: "All agents" }, ...facets.agents.map((k) => ({ value: k, label: `${fmt.humanize(k)} agent` }))], state.agent_key, { "aria-label": "Agent" }), "agent_key");
      const statusSel = bind(ui.select([{ value: "", label: "Any status" }, ...facets.statuses], state.status, { "aria-label": "Status" }), "status");
      const levelSel = bind(ui.select([{ value: "", label: "Any level" }, ...facets.levels], state.level, { "aria-label": "Level" }), "level");
      const daysSel = bind(ui.select([{ value: "1", label: "Last 24 hours" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" },
        { value: "90", label: "Last 90 days" }, { value: "", label: "All time" }], state.days, { "aria-label": "Time range" }), "days");

      const runChip = el("span");
      const paintRunChip = () => {
        ui.clear(runChip);
        if (!state.workflow_run_id) return;
        runChip.appendChild(el("span", { class: "chip" }, `Workflow run #${state.workflow_run_id}`,
          el("button", { class: "icon-btn", type: "button", "aria-label": "Clear workflow run filter", onClick: () => { state.workflow_run_id = ""; paintRunChip(); reload(); } }, icon("x"))));
      };
      paintRunChip();

      const clearBtn = ui.button("Clear filters", { variant: "ghost", onClick: () => {
        Object.assign(state, { search: "", actor_type: "", agent_key: "", status: "", level: "", days: "7", workflow_run_id: "" });
        search.value = ""; actorSel.value = ""; agentSel.value = ""; statusSel.value = ""; levelSel.value = ""; daysSel.value = "7";
        paintRunChip(); reload();
      } });

      const live = ui.switchControl(false, (on) => {
        state.live = on;
        clearInterval(timer);
        if (on) { state.page = 1; refresh(); timer = setInterval(() => { if (document.visibilityState === "visible" && state.page === 1 && !document.querySelector(".drawer")) refresh(); }, 10000); }
      }, "Live (10s)");

      container.append(
        ui.pageHead("Activity Logs", "Every action taken by AI agents, workflows, users and the system, with outcome and timing", [
          live, ui.button("Refresh", { iconName: "refresh", onClick: refresh }),
          ui.button("Export CSV", { iconName: "download", onClick: () => api.download("/logs/export", query(), "ai-business-ops-activity.csv") })]),
        el("div", { class: "toolbar" }, search, actorSel, agentSel, statusSel, levelSel, daysSel, runChip, clearBtn, summary),
        body);
      await refresh();
      return () => clearInterval(timer);
    },
  };
})();
