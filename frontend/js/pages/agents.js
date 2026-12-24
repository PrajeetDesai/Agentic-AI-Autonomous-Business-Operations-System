/* AI Agent Control Center: status, assigned work, run/enable/pause, history, orchestration and AI provider. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const AGENT_ICONS = { manager: "sparkles", email: "mail", document: "file", task: "tasks", priority: "flag",
    workflow: "zap", reporting: "chart", monitoring: "gauge" };
  const GOALS = [
    { value: "full_cycle", label: "Full operations cycle" },
    { value: "process_inbox", label: "Process inbox" },
    { value: "process_documents", label: "Process documents" },
    { value: "prioritize", label: "Re-prioritise work" },
    { value: "daily_report", label: "Daily report" },
    { value: "health_check", label: "Health check" },
  ];

  function providerBar(status, ctx) {
    const current = status.providers.find((p) => p.name === status.provider) || {};
    const live = status.provider !== "mock";
    const testBtn = ctx.can("settings:manage") ? ui.button("Test connection", {
      size: "sm", iconName: "plug",
      onClick: async () => {
        const res = await api.post("/agents/ai/test");
        ui.toast(res.ok ? `${fmt.humanize(res.provider)} responded: ${res.message}` : `Connection failed: ${res.message}`, res.ok ? "success" : "error", 8000);
      },
    }) : null;
    return el("div", { class: "card card-pad mb-16" }, el("div", { class: "row between" },
      el("div", { class: "row nowrap" },
        el("div", { class: "agent-icon", style: { width: "38px", height: "38px", borderRadius: "10px", background: "var(--accent-soft)", color: "var(--accent-text)", display: "grid", placeItems: "center" } }, icon("cpu")),
        el("div", null,
          el("div", { class: "strong" }, `AI provider: ${current.label || status.provider}`),
          el("div", { class: "muted small" }, live ? `Model ${status.model} · structured outputs validated with Pydantic` : "Offline heuristic engine – no API credentials required",
            status.fallback_to_mock && live ? " · falls back to Mock AI on errors" : ""))),
      el("div", { class: "row" }, live ? ui.badge(current.configured ? "Credentials found" : "Credentials missing", current.configured ? "good" : "critical", true) : ui.badge("Mock mode", "accent", true),
        testBtn, ctx.can("settings:read") ? el("a", { class: "btn sm", href: "#/settings?tab=ai" }, icon("sliders"), "Configure") : null)));
  }

  function orchestrationCard(ctx, onDone) {
    if (!ctx.can("agents:control")) return null;
    const goal = ui.select(GOALS, "full_cycle");
    const includeReport = el("input", { type: "checkbox" });
    const resultBox = el("div", { class: "mt-16", hidden: true });
    const run = ui.button("Run Manager Agent", {
      variant: "primary", iconName: "play",
      onClick: async () => {
        const result = await api.post("/agents/manager/orchestrate", { goal: goal.value, include_report: includeReport.checked });
        ui.clear(resultBox);
        resultBox.hidden = false;
        resultBox.append(
          el("div", { class: `callout ${result.errors && result.errors.length ? "warn" : ""}` }, icon("sparkles"),
            el("div", null, el("div", { class: "strong", text: result.summary }),
              el("div", { class: "small muted", text: `Planner: ${result.planner || "—"} · ${fmt.duration(result.duration_ms)}` }),
              result.reasoning ? el("div", { class: "small mt-8", text: result.reasoning }) : null)),
          el("div", { class: "section-title", text: "Execution trace (LangGraph)" }),
          el("ul", { class: "timeline" }, (result.trace || []).map((t) => el("li", { class: t.status === "success" ? "good" : t.status === "failed" ? "critical" : "muted" },
            el("div", { class: "strong small", text: t.agent || fmt.humanize(t.node) }),
            el("div", { class: "small", text: t.summary || t.error || t.status }),
            t.duration_ms !== undefined ? el("div", { class: "meta", text: fmt.duration(t.duration_ms) }) : null))));
        ui.toast(result.summary, "success");
        onDone();
      },
    });
    return el("div", { class: "card mb-16" },
      el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Manager Agent orchestration" }),
        el("p", { text: "The Manager Agent plans which agents to run with a LangGraph state graph, then coordinates them." }))),
      el("div", { class: "card-body" }, el("div", { class: "row" }, el("div", { style: { minWidth: "240px" } }, ui.field("Goal", goal)),
        el("label", { class: "check", style: { marginTop: "22px" } }, includeReport, "Include a report"),
        el("div", { style: { marginTop: "22px" } }, run)), resultBox));
  }

  function openHistory(agent) {
    const state = { page: 1, status: "" };
    const statusSel = ui.select([{ value: "", label: "All results" }, "success", "failed", "skipped"], "");
    const list = el("div");
    const d = ui.drawer({ title: `${agent.name} – execution history`, subtitle: agent.description, body: el("div", null, el("div", { class: "toolbar" }, statusSel), list) });
    async function load() {
      ui.clear(list).appendChild(ui.loading());
      try {
        const data = await api.get(`/agents/${agent.key}/history`, { page: state.page, page_size: 15, status: state.status });
        ui.clear(list);
        if (!data.items.length) { list.appendChild(ui.empty("No runs recorded", "Run the agent to see its history here.", "clock")); return; }
        data.items.forEach((log) => {
          const details = el("div", { hidden: true, class: "mt-8" }, ui.json(log.details));
          const toggle = el("button", { class: "btn ghost xs" }, "Details");
          toggle.addEventListener("click", () => { details.hidden = !details.hidden; });
          list.appendChild(el("div", { class: "card card-pad mb-8" },
            el("div", { class: "row between" }, el("div", { class: "row" }, ui.statusBadge("log", log.status),
              el("span", { class: "small faint", text: `${fmt.dateTime(log.created_at)} · ${fmt.duration(log.duration_ms)}` })), toggle),
            el("div", { class: "small mt-8 wrap-anywhere", text: log.message }), details));
        });
        list.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; load(); } }));
      } catch (e) { ui.clear(list).appendChild(ui.empty("Could not load history", e.message, "alert")); }
    }
    statusSel.addEventListener("change", () => { state.status = statusSel.value; state.page = 1; load(); });
    load();
    return d;
  }

  function agentCard(agent, ctx, reload) {
    const canControl = ctx.can("agents:control");
    const toggle = ui.switchControl(agent.enabled, async (checked, input) => {
      input.disabled = true;
      try {
        await api.post(`/agents/${agent.key}/${checked ? "enable" : "pause"}`);
        ui.toast(`${agent.name} ${checked ? "enabled" : "paused"}`, checked ? "success" : "warning");
        reload();
      } catch (e) { input.checked = !checked; ui.handleError(e); } finally { input.disabled = false; }
    }, agent.enabled ? "Enabled" : "Paused", !canControl);
    const runBtn = canControl ? ui.button("Run now", {
      size: "sm", variant: "primary", iconName: "play", disabled: !agent.enabled,
      onClick: async () => {
        const res = await api.post(`/agents/${agent.key}/run`, { payload: {} });
        ui.toast(`${agent.name}: ${res.summary}`, "success", 6000);
        reload();
      },
    }) : null;
    const work = agent.assigned_work || {};
    return el("div", { class: "card card-pad agent-card" },
      el("div", { class: "agent-head" },
        el("div", { class: "row nowrap", style: { alignItems: "flex-start" } }, el("div", { class: "agent-icon" }, icon(AGENT_ICONS[agent.key] || "cpu")),
          el("div", null, el("h3", { text: agent.name }), el("p", { class: "muted small", text: agent.description }))),
        ui.statusBadge("agent", agent.status)),
      el("div", { class: "queue" }, icon("layers"), el("span", { text: work.label || "No queued work" })),
      el("div", { class: "agent-stats" },
        el("div", null, el("small", { text: "Runs" }), el("strong", { text: fmt.number(agent.total_runs) })),
        el("div", null, el("small", { text: "Success rate" }), el("strong", { text: fmt.pct(agent.success_rate) })),
        el("div", null, el("small", { text: "Avg time" }), el("strong", { text: agent.total_runs ? fmt.duration(agent.avg_processing_ms) : "—" }))),
      el("div", { class: "small mt-12" }, el("span", { class: "faint", text: "Last run: " }), agent.last_run_at ? fmt.relative(agent.last_run_at) : "never",
        agent.last_duration_ms !== null ? el("span", { class: "faint", text: ` · ${fmt.duration(agent.last_duration_ms)}` }) : null),
      agent.last_result_summary ? el("div", { class: "small muted mt-8 wrap-anywhere", text: agent.last_result_summary }) : null,
      agent.status === "error" && agent.last_error ? el("div", { class: "callout critical mt-12 small" }, icon("alert"),
        el("div", null, el("div", { class: "strong", text: `Last error ${fmt.relative(agent.last_error_at)}` }), el("div", { class: "wrap-anywhere", text: agent.last_error }))) : null,
      el("div", { class: "row between mt-16" }, toggle, el("div", { class: "row" },
        ui.button("History", { size: "sm", iconName: "clock", onClick: () => openHistory(agent) }), runBtn)));
  }

  window.OpsPilot.pages.agents = {
    async render(container, _params, ctx) {
      const [agents, status] = await Promise.all([api.get("/agents"), api.get("/agents/ai/status")]);
      const grid = el("div", { class: "grid grid-2" });
      const paint = (list) => { ui.clear(grid); list.forEach((a) => grid.appendChild(agentCard(a, ctx, reload))); };
      async function reload() {
        grid.classList.add("page-loading");
        try { paint(await api.get("/agents")); } catch (e) { ui.handleError(e); } finally { grid.classList.remove("page-loading"); }
      }
      const running = agents.filter((a) => a.status === "running").length;
      const errors = agents.filter((a) => a.status === "error").length;
      const totalRuns = agents.reduce((s, a) => s + a.total_runs, 0);
      container.append(
        ui.pageHead("AI Agent Control Center", "Eight independent agents coordinated by the Manager Agent",
          [ui.button("Refresh", { iconName: "refresh", onClick: reload })]),
        el("div", { class: "kpi-grid" },
          ui.kpi({ label: "Agents enabled", value: `${agents.filter((a) => a.enabled).length}/${agents.length}`, iconName: "cpu" }),
          ui.kpi({ label: "Running now", value: running }),
          ui.kpi({ label: "In error", value: errors, subClass: errors ? "bad" : "good", sub: errors ? "Check details below" : "No errors" }),
          ui.kpi({ label: "Total runs", value: fmt.number(totalRuns) })),
        providerBar(status, ctx), orchestrationCard(ctx, reload), grid);
      paint(agents);
      const timer = setInterval(() => { if (document.visibilityState === "visible") reload(); }, 20000);
      return () => clearInterval(timer);
    },
  };
})();
