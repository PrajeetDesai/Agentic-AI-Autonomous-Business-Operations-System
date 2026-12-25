/* Business Reports: live period reports, saved AI-narrated reports, PDF/CSV export and operational monitoring. */
(function () {
  "use strict";
  const { api, ui, charts } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const REPORT_TYPES = [
    { value: "daily", label: "Daily business summary" }, { value: "weekly", label: "Weekly operations report" },
    { value: "monthly", label: "Monthly operations report" }, { value: "department", label: "Department performance" },
    { value: "employee", label: "Employee task performance" }, { value: "agent", label: "AI agent performance" },
    { value: "workflow", label: "Workflow statistics" },
  ];
  const SEVERITY = { critical: { cls: "critical", label: "Critical" }, warning: { cls: "warning", label: "Warning" }, info: { cls: "info", label: "Info" } };
  const hours = (h) => (h === null || h === undefined ? "—" : h >= 48 ? `${(h / 24).toFixed(1)} d` : `${Number(h).toFixed(1)} h`);
  const pct = (v) => fmt.pct(v);

  function segmented(options, active, onChange) {
    const wrap = el("div", { class: "segmented", role: "group" });
    options.forEach((o) => {
      const b = el("button", { type: "button", class: o.value === active ? "active" : "", "aria-pressed": String(o.value === active), text: o.label });
      b.addEventListener("click", () => {
        wrap.querySelectorAll("button").forEach((x) => { x.classList.remove("active"); x.setAttribute("aria-pressed", "false"); });
        b.classList.add("active"); b.setAttribute("aria-pressed", "true");
        onChange(o.value);
      });
      wrap.appendChild(b);
    });
    return wrap;
  }

  function tableCard(title, subtitle, table, extra) {
    return el("div", { class: "card mb-16" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: title }), subtitle ? el("p", { text: subtitle }) : null), extra || null),
      el("div", { class: "card-body", style: { paddingTop: "8px" } }, table));
  }

  // ------------------------------------------------------------------ live report
  function departmentTable(rows) {
    return ui.table({
      columns: [
        { key: "name", label: "Department", render: (d) => el("span", { class: "strong", text: d.name }) },
        { key: "members", label: "Members", num: true },
        { key: "created", label: "Created", num: true },
        { key: "completed", label: "Completed", num: true },
        { key: "open", label: "Open", num: true },
        { key: "overdue", label: "Overdue", num: true, render: (d) => d.overdue ? el("span", { style: { color: "var(--critical-text)" }, text: String(d.overdue) }) : "0" },
        { key: "completion_rate", label: "Completion", num: true, render: (d) => pct(d.completion_rate) },
        { key: "avg_priority_score", label: "Avg priority", num: true },
        { key: "avg_completion_hours", label: "Avg time to done", num: true, render: (d) => hours(d.avg_completion_hours) },
      ],
      rows, emptyTitle: "No departments",
    });
  }

  function employeeTable(rows) {
    return ui.table({
      columns: [
        { key: "name", label: "Employee", render: (e) => el("div", null, el("div", { class: "strong", text: e.name }), el("div", { class: "small faint", text: fmt.humanize(e.role) })) },
        { key: "department", label: "Department" },
        { key: "open", label: "Open", num: true },
        { key: "completed", label: "Completed", num: true },
        { key: "overdue", label: "Overdue", num: true, render: (e) => e.overdue ? el("span", { style: { color: "var(--critical-text)" }, text: String(e.overdue) }) : "0" },
        { key: "on_time_rate", label: "On time", num: true, render: (e) => pct(e.on_time_rate) },
        { key: "avg_completion_hours", label: "Avg time to done", num: true, render: (e) => hours(e.avg_completion_hours) },
        { key: "workload_score", label: "Workload", num: true, render: (e) => el("span", { title: "Open tasks weighted by priority (low 0.5, medium 1, high 2, critical 3)", text: String(e.workload_score) }) },
      ],
      rows, emptyTitle: "No employee activity", emptyText: "Task activity for this period appears here.",
    });
  }

  function agentTable(rows) {
    return ui.table({
      columns: [
        { key: "name", label: "Agent", render: (a) => el("a", { href: "#/agents", class: "strong", text: a.name }) },
        { key: "status", label: "Status", render: (a) => a.enabled ? ui.statusBadge("agent", a.status) : ui.badge("Paused", "warn", true) },
        { key: "runs_in_period", label: "Runs", num: true },
        { key: "failures_in_period", label: "Failures", num: true },
        { key: "success_rate", label: "Success", num: true, render: (a) => pct(a.success_rate) },
        { key: "avg_processing_ms", label: "Avg processing", num: true, render: (a) => fmt.duration(a.avg_processing_ms) },
        { key: "lifetime_runs", label: "Lifetime runs", num: true },
      ],
      rows, emptyTitle: "No agents",
    });
  }

  function workflowTable(rows) {
    return ui.table({
      columns: [
        { key: "name", label: "Workflow", render: (w) => el("a", { href: `#/workflows?workflow=${w.workflow_id}`, class: "strong", text: w.name }) },
        { key: "trigger_type", label: "Trigger", render: (w) => fmt.humanize(w.trigger_type) },
        { key: "is_active", label: "State", render: (w) => w.is_active ? ui.badge("Active", "good", true) : ui.badge("Inactive", "", true) },
        { key: "runs", label: "Runs", num: true },
        { key: "completed", label: "Completed", num: true },
        { key: "failed", label: "Failed", num: true },
        { key: "waiting_approval", label: "Awaiting approval", num: true },
        { key: "success_rate", label: "Success", num: true, render: (w) => pct(w.success_rate) },
        { key: "avg_duration_ms", label: "Avg duration", num: true, render: (w) => fmt.duration(w.avg_duration_ms) },
        { key: "last_run_at", label: "Last run", render: (w) => fmt.relative(w.last_run_at) },
      ],
      rows, emptyTitle: "No workflows",
    });
  }

  function liveHero(d) {
    const t = d.tasks;
    return el("div", { class: "card hero mb-16" },
      el("div", null,
        el("div", { class: "caption", text: `Task completion rate · ${d.label}` }),
        el("div", { class: "figure" }, t.completion_rate === null ? "—" : String(t.completion_rate), el("small", { text: "%" })),
        el("div", { class: "small faint mt-8", text: `${fmt.number(t.completed)} completed · ${fmt.number(t.created)} created · ${fmt.number(t.open)} open` })),
      el("div", { style: { flex: 1, minWidth: "220px" } },
        el("div", { class: "meter good" }, el("span", { style: { width: `${Math.min(100, t.completion_rate || 0)}%` } })),
        d.top_department ? el("p", { class: "small muted mt-8" }, icon("flag"), ` Top department: ${d.top_department.name} (${d.top_department.completed} completed)`) : null,
        el("p", { class: "faint small mt-8", text: `Generated ${fmt.dateTime(d.generated_at)}` })));
  }

  function liveKpis(d) {
    const { tasks: t, emails: e, documents: doc, workflows: w, approvals: a } = d;
    return el("div", { class: "kpi-grid" },
      ui.kpi({ label: "Overdue tasks", value: t.overdue, sub: `${t.unassigned} unassigned · ${t.escalated} escalated`, subClass: t.unassigned || t.escalated ? "bad" : "", href: "#/tasks?overdue=1", iconName: "tasks" }),
      ui.kpi({ label: "On-time completion", value: pct(t.on_time_rate), sub: `Avg ${hours(t.avg_completion_hours)} to done` }),
      ui.kpi({ label: "Emails processed", value: e.processed, sub: `${e.received} received · ${e.urgent} urgent`, href: "#/emails", iconName: "mail" }),
      ui.kpi({ label: "Documents analysed", value: doc.processed, sub: `${doc.tasks_created} task(s) extracted`, href: "#/documents", iconName: "file" }),
      ui.kpi({ label: "Workflow success", value: pct(w.success_rate), sub: `${w.total_runs} run(s) · ${w.failed} failed`, subClass: w.failed ? "bad" : "", href: "#/workflows", iconName: "zap" }),
      ui.kpi({ label: "Approvals", value: a.requested, sub: `${a.pending} pending · ${a.avg_decision_hours === null ? "no decisions yet" : `avg ${hours(a.avg_decision_hours)} to decide`}`, href: "#/approvals", iconName: "shield" }));
  }

  function liveCharts(d) {
    const tr = d.trend;
    const sources = Object.entries(d.tasks.by_source || {}).sort((x, y) => y[1] - x[1]);
    const depts = [...d.departments].sort((x, y) => (y.completion_rate || 0) - (x.completion_rate || 0));
    return el("div", { class: "grid grid-2 mb-16" },
      charts.card({ title: "Activity trend", subtitle: `Daily, ${tr.labels.length} days`, className: "span-2",
        build: charts.line(tr.labels, [{ label: "Tasks created", data: tr.created }, { label: "Tasks completed", data: tr.completed }, { label: "Emails received", data: tr.emails }]) }),
      charts.card({ title: "Tasks by source", subtitle: "Origin of tasks created this period",
        build: charts.bars(sources.map(([k]) => fmt.humanize(k)), [{ label: "Tasks", data: sources.map(([, v]) => v) }], { horizontal: true, values: true }) }),
      charts.card({ title: "Completion rate by department", subtitle: "Completed ÷ (completed + open), this period", valueFormat: (v) => `${v}%`,
        build: charts.bars(depts.map((x) => x.name), [{ label: "Completion rate", data: depts.map((x) => x.completion_rate || 0) }], { horizontal: true, percent: true, values: true, max: 100 }) }));
  }

  // ------------------------------------------------------------------ saved reports
  function narrativeView(n) {
    if (!n || !n.headline) return null;
    const list = (title, items, iconName) => items && items.length ? el("div", null, el("div", { class: "section-title", text: title }),
      el("ul", { class: "plain-list" }, items.map((t) => el("li", null, icon(iconName), el("span", { text: t }))))) : null;
    return el("div", null,
      el("div", { class: "callout mb-16" }, icon("sparkles"), el("div", null, el("div", { class: "strong", text: n.headline }),
        el("div", { class: "small mt-8", text: n.summary }))),
      list("Highlights", n.highlights, "check"), list("Risks", n.risks, "alert"), list("Recommendations", n.recommendations, "flag"),
      n.ai_provider ? el("p", { class: "faint small mt-12", text: `Narrative written by the Reporting Agent (${n.ai_provider === "mock" ? "Mock AI" : fmt.humanize(n.ai_provider)})` }) : null);
  }

  function openReport(id, ctx, onChange) {
    const d = ui.drawer({ title: `Report #${id}`, body: ui.loading() });
    (async () => {
      try {
        const r = await api.get(`/reports/saved/${id}`);
        const data = r.data || {};
        d.setTitle(r.title, el("span", { class: "row" }, ui.badge(r.report_type, "accent"), el("span", { class: "faint small", text: `${fmt.date(r.period_start)} – ${fmt.date(r.period_end)} · ${r.generated_by || "AI Business Ops"}` })));
        const t = data.tasks || {};
        d.setBody(el("div", null, narrativeView(r.narrative),
          el("div", { class: "section-title", text: "Key metrics" }),
          el("div", { class: "kpi-grid" },
            ui.kpi({ label: "Tasks completed", value: t.completed, sub: `${fmt.number(t.created)} created` }),
            ui.kpi({ label: "Completion rate", value: pct(t.completion_rate) }),
            ui.kpi({ label: "Overdue", value: t.overdue }),
            ui.kpi({ label: "Emails processed", value: (data.emails || {}).processed }),
            ui.kpi({ label: "Workflow runs", value: (data.workflows || {}).total_runs, sub: `${(data.workflows || {}).failed || 0} failed` })),
          (data.departments || []).length ? el("div", null, el("div", { class: "section-title", text: "Departments" }), departmentTable(data.departments)) : null,
          (data.employees || []).length ? el("div", null, el("div", { class: "section-title", text: "Employees" }), employeeTable(data.employees)) : null,
          (data.agents || []).length ? el("div", null, el("div", { class: "section-title", text: "AI agents" }), agentTable(data.agents)) : null,
          (data.workflow_breakdown || []).length ? el("div", null, el("div", { class: "section-title", text: "Workflows" }), workflowTable(data.workflow_breakdown)) : null));
        const footer = [];
        if (ctx.can("reports:export")) {
          footer.push(ui.button("PDF", { size: "sm", iconName: "download", onClick: () => api.download(`/reports/saved/${r.id}/export`, { format: "pdf" }, `report-${r.id}.pdf`) }),
            ui.button("CSV", { size: "sm", iconName: "download", onClick: () => api.download(`/reports/saved/${r.id}/export`, { format: "csv" }, `report-${r.id}.csv`) }),
            ui.button("Delete", { size: "sm", variant: "danger", iconName: "trash", onClick: async () => {
              if (!(await ui.confirm({ title: "Delete report?", message: `“${r.title}” will be permanently deleted.`, confirmLabel: "Delete", danger: true }))) return;
              const res = await api.del(`/reports/saved/${r.id}`);
              ui.toast(res.message, "success"); d.close(); onChange();
            } }));
        }
        d.setFooter(footer);
      } catch (e) { d.setBody(ui.empty("Report unavailable", e.message, "alert")); }
    })();
  }

  function generateDialog(ctx, onDone) {
    const type = ui.select(REPORT_TYPES, "daily");
    ui.modal({
      title: "Generate report", subtitle: "The Reporting Agent compiles metrics and writes an executive narrative.",
      body: el("div", { class: "form-grid" }, ui.field("Report type", type, "Daily covers 24 hours, monthly 30 days, the rest 7 days.", "full")),
      actions: [{ label: "Cancel", variant: "ghost" }, { label: "Generate", variant: "primary", icon: "sparkles", onClick: async () => {
        const res = await api.post("/reports/generate", { report_type: type.value });
        ui.toast(res.message, "success", 6000);
        onDone(res.report);
        return true;
      } }],
    });
  }

  // ------------------------------------------------------------------ page
  window.OpsPilot.pages.reports = {
    async render(container, params, ctx) {
      const state = { tab: params.get("tab") || (params.get("report") ? "saved" : "live"), period: params.get("period") || "weekly", department_id: "", type: "", page: 1 };
      const departments = await api.get("/departments").catch(() => []);
      const tabHost = el("div");
      const body = el("div");
      const exportBtns = el("div", { class: "row" });

      function paintHeaderActions() {
        ui.clear(exportBtns);
        if (state.tab === "live" && ctx.can("reports:export")) {
          exportBtns.append(
            ui.button("CSV", { iconName: "download", title: "Export this period as CSV", onClick: () => api.download("/reports/export", { period: state.period, format: "csv" }, `ai-business-ops-${state.period}-report.csv`) }),
            ui.button("PDF", { iconName: "download", title: "Export this period as PDF", onClick: () => api.download("/reports/export", { period: state.period, format: "pdf" }, `ai-business-ops-${state.period}-report.pdf`) }));
        }
      }

      async function loadLive() {
        const d = await api.get("/reports/overview", { period: state.period });
        const deptSel = ui.select([{ value: "", label: "All departments" }, ...departments.map((x) => ({ value: x.id, label: x.name }))], state.department_id, { "aria-label": "Filter employees by department" });
        const employeeHost = el("div", null, employeeTable(d.employees));
        deptSel.addEventListener("change", async () => {
          state.department_id = deptSel.value;
          try {
            const rows = await api.get("/reports/employees", { period: state.period, department_id: state.department_id });
            ui.clear(employeeHost).appendChild(employeeTable(rows));
          } catch (e) { ui.handleError(e); }
        });
        return el("div", null,
          el("div", { class: "toolbar" }, segmented([{ value: "daily", label: "Daily" }, { value: "weekly", label: "Weekly" }, { value: "monthly", label: "Monthly" }], state.period,
            (p) => { state.period = p; ctx.setParams({ tab: "live", period: p }); refresh(); })),
          liveHero(d), liveKpis(d), liveCharts(d),
          tableCard("Department performance", "Task throughput, backlog and speed by department", departmentTable(d.departments)),
          tableCard("Employee task performance", ctx.user.role === "employee" ? "Your own task performance" : "Open work, completions and timeliness per person", employeeHost,
            ctx.user.role === "employee" ? null : el("div", { style: { width: "200px" } }, deptSel)),
          tableCard("AI agent performance", "Runs, failures and processing time in this period", agentTable(d.agents)),
          tableCard("Workflow statistics", "Runs and outcomes per workflow in this period", workflowTable(d.workflow_breakdown || [])));
      }

      async function loadSaved() {
        const data = await api.get("/reports/saved", { report_type: state.type, page: state.page, page_size: 20 });
        const typeSel = ui.select([{ value: "", label: "All report types" }, ...REPORT_TYPES], state.type);
        typeSel.addEventListener("change", () => { state.type = typeSel.value; state.page = 1; refresh(); });
        const card = el("div", { class: "card" }, ui.table({
          columns: [
            { key: "title", label: "Report", render: (r) => el("div", { style: { minWidth: "240px" } }, el("div", { class: "strong", text: r.title }),
              r.narrative && r.narrative.headline ? el("div", { class: "small faint", text: r.narrative.headline }) : null) },
            { key: "type", label: "Type", render: (r) => ui.badge(r.report_type, "accent") },
            { key: "period", label: "Period", render: (r) => `${fmt.date(r.period_start)} – ${fmt.date(r.period_end)}` },
            { key: "by", label: "Generated by", render: (r) => r.generated_by },
            { key: "created", label: "Created", render: (r) => fmt.relative(r.created_at) },
          ],
          rows: data.items, onRowClick: (r) => openReport(r.id, ctx, refresh),
          emptyTitle: "No saved reports", emptyText: "Generate a report, or let the scheduled Daily Summary workflow create one.",
        }));
        if (data.total > data.page_size) card.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; refresh(); } }));
        const actions = [typeSel];
        if (ctx.can("reports:export")) actions.push(ui.button("Generate report", { variant: "primary", iconName: "sparkles", onClick: () => generateDialog(ctx, (report) => { refresh(); openReport(report.id, ctx, refresh); }) }));
        return el("div", null, el("div", { class: "toolbar" }, actions), card);
      }

      async function loadMonitoring() {
        const m = await api.get("/monitoring/status");
        const last = m.last_check || {};
        const live = m.live_metrics || {};
        const s = m.scheduler || {};
        const score = last.health_score;
        const level = score === undefined || score === null ? "" : score >= 85 ? "good" : score >= 60 ? "warn" : "critical";
        const alerts = (last.alerts || []).map((a) => {
          const sev = SEVERITY[a.severity] || SEVERITY.info;
          return el("a", { class: `alert ${sev.cls}`, href: a.link || "#/reports?tab=monitoring", style: { color: "inherit", textDecoration: "none" } },
            icon(a.severity === "info" ? "info" : "alert"), el("div", null, el("div", { class: "strong small", text: sev.label }), el("div", { class: "small", text: a.message })));
        });
        const metric = (label, value, bad, href) => el(href ? "a" : "div", { class: "metric-tile", href },
          el("small", { text: label }), el("strong", { class: bad && (Array.isArray(value) ? value.length : value > 0) ? "bad" : "", text: Array.isArray(value) ? (value.length ? value.join(", ") : "None") : String(value ?? "—") }));
        const runBtn = ctx.can("agents:control") ? ui.button("Run monitoring check", { variant: "primary", iconName: "activity", onClick: async () => {
          const res = await api.post("/monitoring/run");
          ui.toast(res.summary || "Monitoring check complete", "success", 6000);
          refresh();
        } }) : null;
        return el("div", null,
          el("div", { class: "grid grid-3 mb-16" },
            el("div", { class: "card hero" }, el("div", null,
              el("div", { class: "caption", text: "Operational health score" }),
              el("div", { class: "figure" }, score === undefined || score === null ? "—" : String(score), el("small", { text: " /100" })),
              el("div", { class: "row mt-8" }, ui.badge({ good: "Healthy", warn: "Needs attention", critical: "At risk" }[level] || "Not checked yet", level, true),
                last.checked_at ? el("span", { class: "faint small", text: `Checked ${fmt.relative(last.checked_at)}` }) : null),
              el("p", { class: "faint small mt-8", text: `${last.notifications_sent || 0} alert notification(s) and ${last.reminders_sent || 0} reminder(s) sent in the last check.` }),
              runBtn ? el("div", { class: "mt-12" }, runBtn) : null)),
            el("div", { class: "card span-2" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Active alerts" }), el("p", { text: "From the most recent Monitoring Agent check" }))),
              el("div", { class: "card-body" }, alerts.length ? alerts : ui.empty("No active alerts", "Everything the Monitoring Agent checks is within thresholds.", "check")))),
          el("div", { class: "card mb-16" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Pending work & failures" }), el("p", { text: "Live values, recalculated now" }))),
            el("div", { class: "card-body metric-grid" },
              metric("Open tasks", live.open_tasks, false, "#/tasks"), metric("Overdue tasks", live.overdue_tasks, true, "#/tasks?overdue=1"),
              metric("Critical tasks", live.critical_tasks, true, "#/tasks"), metric("Unassigned tasks", live.unassigned_tasks, true, "#/tasks?assignee=unassigned"),
              metric("Unassigned & due soon", live.due_soon_unassigned, true, "#/tasks?assignee=unassigned"),
              metric("Unprocessed emails", live.unprocessed_emails, false, "#/emails"), metric("Stale emails", live.stale_emails, true, "#/emails"),
              metric("Failed emails", live.failed_emails, true, "#/emails?status=failed"), metric("Unprocessed documents", live.unprocessed_documents, false, "#/documents"),
              metric("Failed documents", live.failed_documents, true, "#/documents"), metric("Pending approvals", live.pending_approvals, false, "#/approvals"),
              metric("Stale approvals", live.stale_approvals, true, "#/approvals"), metric("Failed workflows (24h)", live.failed_workflows_24h, true, "#/workflows?tab=runs"),
              metric("Stuck workflows", live.stuck_workflows, true, "#/workflows?tab=runs"), metric("Retrying workflows", live.retrying_workflows, true, "#/workflows?tab=runs"),
              metric("Agents in error", live.agents_in_error, true, "#/agents"), metric("Agents paused", live.agents_paused, false, "#/agents"))),
          el("div", { class: "card" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Scheduler" }), el("p", { text: "Background loop that runs monitoring, scheduled workflows, retries and the autopilot" }))),
            el("div", { class: "card-body" }, ui.kv([
              ["State", s.running ? ui.badge("Running", "good", true) : s.enabled ? ui.badge("Stopped", "warn", true) : ui.badge("Disabled", "", true)],
              ["Tick interval", s.interval_seconds ? `${s.interval_seconds}s` : null], ["Started", fmt.dateTime(s.started_at)],
              ["Last tick", fmt.relative(s.last_tick_at)], ["Ticks", s.tick_count], ["Last monitoring check", fmt.relative(s.last_monitoring_at)],
              ["Last autopilot run", fmt.relative(s.last_autopilot_at)], ["Workflow work due now", m.due_workflow_work],
              ["Last error", s.last_error ? el("span", { style: { color: "var(--critical-text)" }, text: s.last_error }) : "None"]]))));
      }

      async function refresh() {
        body.classList.add("page-loading");
        try {
          charts.destroyAll();
          const view = state.tab === "saved" ? await loadSaved() : state.tab === "monitoring" ? await loadMonitoring() : await loadLive();
          ui.clear(body).appendChild(view);
          paintHeaderActions();
        } catch (e) { ui.handleError(e); } finally { body.classList.remove("page-loading"); }
      }

      tabHost.appendChild(ui.tabs([{ key: "live", label: "Live report" }, { key: "saved", label: "Saved reports" }, { key: "monitoring", label: "Monitoring" }], state.tab,
        (key) => { state.tab = key; state.page = 1; ctx.setParams(key === "live" ? { tab: key, period: state.period } : { tab: key }); refresh(); }));
      container.append(ui.pageHead("Business Reports", "Daily, weekly and monthly performance across departments, people, AI agents and workflows",
        [exportBtns, ui.button("Refresh", { iconName: "refresh", onClick: refresh })]), tabHost, body);
      await refresh();
      const reportId = Number(params.get("report"));
      if (reportId) openReport(reportId, ctx, refresh);
      return () => charts.destroyAll();
    },
  };
})();
