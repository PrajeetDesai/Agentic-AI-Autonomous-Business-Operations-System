/* Executive Dashboard: health, KPIs, charts, deadlines and activity (organisation or personal scope). */
(function () {
  "use strict";
  const { api, ui, charts } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const SEVERITY = { critical: { cls: "critical", icon: "alert", label: "Critical" },
    warning: { cls: "warning", icon: "alert", label: "Warning" }, info: { cls: "info", icon: "info", label: "Info" } };

  function healthHero(data) {
    const score = data.health_score;
    const level = score === null || score === undefined ? null : score >= 85 ? "good" : score >= 60 ? "warn" : "critical";
    const label = { good: "Healthy", warn: "Needs attention", critical: "At risk" }[level] || "Not checked yet";
    return el("div", { class: "card hero" },
      el("div", null,
        el("div", { class: "caption", text: "Operational health score" }),
        el("div", { class: "figure" }, score === null || score === undefined ? "—" : String(score), el("small", { text: " /100" })),
        el("div", { class: "row mt-8" }, ui.badge(label, level || "", true),
          data.monitoring_checked_at ? el("span", { class: "faint small", text: `Checked ${fmt.relative(data.monitoring_checked_at)}` }) : null)),
      el("div", { style: { flex: 1, minWidth: "180px" } },
        el("div", { class: `meter ${level === "warn" ? "warn" : level || ""}` }, el("span", { style: { width: `${score || 0}%` } })),
        el("p", { class: "faint small mt-8", text: "Computed by the Monitoring Agent from overdue work, stale emails and approvals, failed workflows and agent errors." })));
  }

  function alertsCard(alerts) {
    const body = el("div", { class: "card-body" });
    if (!alerts.length) body.appendChild(ui.empty("No active alerts", "Everything the Monitoring Agent checks is within thresholds.", "check"));
    alerts.forEach((a) => {
      const sev = SEVERITY[a.severity] || SEVERITY.info;
      body.appendChild(el("a", { class: `alert ${sev.cls}`, href: a.link || "#/dashboard", style: { color: "inherit", textDecoration: "none", display: "flex" } },
        icon(sev.icon), el("div", { style: { flex: 1 } }, el("div", { class: "strong small", text: sev.label }), el("div", { class: "small", text: a.message }))));
    });
    return el("div", { class: "card span-2" }, el("div", { class: "card-head" },
      el("div", null, el("h3", { text: "Operational alerts" }), el("p", { text: "Pending work, failures and agent health" }))), body);
  }

  function kpis(data, personal) {
    const k = data.kpis;
    if (personal) {
      return el("div", { class: "kpi-grid" },
        ui.kpi({ label: "My open tasks", value: k.open_tasks, href: "#/tasks", iconName: "tasks" }),
        ui.kpi({ label: "Overdue", value: k.overdue_tasks, sub: k.overdue_tasks ? "Needs attention" : "On track", subClass: k.overdue_tasks ? "bad" : "good", href: "#/tasks?overdue=1" }),
        ui.kpi({ label: "Due this week", value: k.due_this_week, href: "#/tasks" }),
        ui.kpi({ label: "Completed (7 days)", value: k.completed_7d, sub: `${k.created_7d} created`, iconName: "check" }),
        ui.kpi({ label: "Escalated", value: k.escalated_tasks, href: "#/tasks" }),
        ui.kpi({ label: "My pending requests", value: k.my_pending_requests, href: "#/approvals", iconName: "shield" }));
    }
    return el("div", { class: "kpi-grid" },
      ui.kpi({ label: "Open tasks", value: fmt.number(k.open_tasks), sub: `${k.unassigned_tasks} unassigned`, href: "#/tasks", iconName: "tasks" }),
      ui.kpi({ label: "Overdue tasks", value: k.overdue_tasks, sub: `${k.escalated_tasks} escalated`, subClass: k.escalated_tasks ? "bad" : "", href: "#/tasks?overdue=1" }),
      ui.kpi({ label: "Completed (7 days)", value: k.completed_7d, sub: `${k.created_7d} created`, iconName: "check" }),
      ui.kpi({ label: "Pending approvals", value: k.pending_approvals, href: "#/approvals", iconName: "shield" }),
      ui.kpi({ label: "Urgent emails", value: k.urgent_emails, sub: `${k.emails_new} awaiting triage`, href: "#/emails", iconName: "mail" }),
      ui.kpi({ label: "Docs processed", value: k.documents_processed, href: "#/documents", iconName: "file" }),
      ui.kpi({ label: "Active workflows", value: k.active_workflows, sub: `${k.active_runs} run(s) in flight`, href: "#/workflows", iconName: "zap" }),
      ui.kpi({ label: "Agents online", value: `${k.agents_active}/${k.agents_total}`, sub: k.agents_in_error ? `${k.agents_in_error} in error` : "All healthy",
        subClass: k.agents_in_error ? "bad" : "good", href: "#/agents", iconName: "cpu" }));
  }

  function chartGrid(data, personal) {
    const c = data.charts;
    const trendSeries = [{ label: "Tasks created", data: c.trend.created }, { label: "Tasks completed", data: c.trend.completed }];
    if (!personal && c.trend.emails) trendSeries.push({ label: "Emails received", data: c.trend.emails });
    const grid = el("div", { class: "grid grid-2 mb-16" },
      charts.card({ title: "Activity trend", subtitle: "Last 14 days", className: "span-2", build: charts.line(c.trend.labels, trendSeries) }),
      charts.card({ title: "Tasks by status", subtitle: personal ? "Your tasks" : "All tasks",
        build: charts.bars(c.tasks_by_status.labels.map(fmt.humanize), [{ label: "Tasks", data: c.tasks_by_status.values }], { horizontal: true, values: true }) }),
      charts.card({ title: "Open tasks by priority", subtitle: "Ordered low → critical",
        build: charts.bars(c.tasks_by_priority.labels.map(fmt.humanize), [{ label: "Open tasks", data: c.tasks_by_priority.values }],
          { values: true, colors: (p) => p.ordinal }) }));
    if (!personal) {
      grid.append(
        charts.card({ title: "Department workload", subtitle: "Open vs overdue tasks",
          build: charts.bars(c.department_workload.labels, [{ label: "Open", data: c.department_workload.open },
            { label: "Overdue", data: c.department_workload.overdue }]) }),
        charts.card({ title: "Emails by category", subtitle: "AI triage results",
          build: charts.bars(c.emails_by_category.labels.map(fmt.humanize), [{ label: "Emails", data: c.emails_by_category.values }], { horizontal: true, values: true }) }),
        charts.card({ title: "Agent runs", subtitle: "Lifetime successful vs failed runs", className: "span-2",
          build: charts.bars(c.agent_runs.labels, [{ label: "Successful", data: c.agent_runs.successful, status: "good" },
            { label: "Failed", data: c.agent_runs.failed, status: "critical" }]) }));
    }
    return grid;
  }

  function deadlinesCard(tasks) {
    const body = ui.table({
      columns: [
        { key: "title", label: "Task", render: (t) => el("a", { href: `#/tasks?task=${t.id}`, text: t.title }) },
        { key: "due", label: "Due", render: (t) => ui.dueLabel(t.due_date) },
        { key: "priority", label: "Priority", render: (t) => ui.statusBadge("priority", t.priority) },
        { key: "assignee", label: "Owner", render: (t) => t.assignee ? t.assignee.full_name : el("span", { class: "faint", text: "Unassigned" }) },
      ],
      rows: tasks, emptyTitle: "No upcoming deadlines", emptyText: "Open tasks with due dates appear here.",
    });
    return el("div", { class: "card" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Upcoming deadlines" }),
      el("p", { text: "Open tasks ordered by due date" })), el("a", { class: "btn ghost sm", href: "#/tasks" }, "View all")), el("div", { class: "card-body" }, body));
  }

  function activityCard(logs, canLogs) {
    const list = el("ul", { class: "feed" });
    logs.forEach((log) => {
      const variant = log.status === "failed" ? "critical" : log.status === "skipped" ? "warn" : log.actor_type === "agent" ? "accent" : "";
      list.appendChild(el("li", null,
        el("span", { class: `badge ${variant}`, style: { width: "28px", height: "28px", padding: 0, justifyContent: "center", borderRadius: "8px" } },
          icon({ agent: "cpu", workflow: "zap", user: "user" }[log.actor_type] || "activity")),
        el("div", { style: { minWidth: 0 } }, el("div", { class: "msg", text: log.message }),
          el("time", { text: `${log.actor_name} · ${fmt.relative(log.created_at)}` }))));
    });
    return el("div", { class: "card" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Recent activity" }),
      el("p", { text: "Agents, workflows and people" })), canLogs ? el("a", { class: "btn ghost sm", href: "#/logs" }, "Open logs") : null),
    el("div", { class: "card-body" }, logs.length ? list : ui.empty("No activity yet", null, "activity")));
  }

  function build(container, data, ctx, refresh) {
    const personal = data.scope === "personal";
    ui.clear(container);
    const actions = [ui.button("Refresh", { iconName: "refresh", onClick: refresh })];
    if (ctx.can("agents:control")) {
      actions.push(ui.button("Run operations cycle", {
        variant: "primary", iconName: "sparkles",
        onClick: async () => {
          const result = await api.post("/agents/manager/orchestrate", { goal: "full_cycle" });
          ui.toast(result.summary, result.errors && result.errors.length ? "warning" : "success", 7000);
          await refresh();
        },
      }));
    }
    container.append(ui.pageHead(personal ? "My Dashboard" : "Executive Dashboard",
      `${personal ? "Your work at a glance" : "Live view of autonomous operations"} · updated ${fmt.dateTime(data.generated_at)}`, actions));
    if (personal) {
      container.append(kpis(data, true), chartGrid(data, true),
        el("div", { class: "grid grid-2" }, deadlinesCard(data.upcoming_deadlines), activityCard(data.recent_activity, ctx.can("logs:read"))));
    } else {
      container.append(el("div", { class: "grid grid-3 mb-16" }, healthHero(data), alertsCard(data.alerts || [])),
        kpis(data, false), chartGrid(data, false),
        el("div", { class: "grid grid-2" }, deadlinesCard(data.upcoming_deadlines), activityCard(data.recent_activity, ctx.can("logs:read"))));
    }
  }

  window.OpsPilot.pages.dashboard = {
    async render(container, _params, ctx) {
      const refresh = async () => {
        container.classList.add("page-loading");
        try {
          const fresh = await api.get("/dashboard/summary");
          charts.destroyAll();
          build(container, fresh, ctx, refresh);
        } catch (e) { ui.handleError(e); } finally { container.classList.remove("page-loading"); }
      };
      const data = await api.get("/dashboard/summary");
      build(container, data, ctx, refresh);
      const timer = setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 60000);
      return () => clearInterval(timer);
    },
  };
})();
