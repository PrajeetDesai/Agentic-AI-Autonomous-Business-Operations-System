/* Approval Center: pending human-in-the-loop requests, signed decisions, history and record verification. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const ACTION_LABELS = {
    send_email_reply: "Send email reply", send_email: "Send email", create_calendar_event: "Create calendar event",
    workflow_gate: "Workflow approval gate", workflow_step: "Workflow step",
  };
  const ACTION_ICONS = { send_email_reply: "send", send_email: "send", create_calendar_event: "calendar", workflow_gate: "shield" };
  const ENTITY_ROUTES = { email: "emails?email=", task: "tasks?task=", document: "documents?document=" };

  function actionLabel(type) { return ACTION_LABELS[type] || fmt.humanize(type); }

  function canDecide(approval, ctx) {
    if (!ctx.can("approvals:decide") || approval.status !== "pending") return { ok: false };
    if (approval.requested_by_user && approval.requested_by_user.id === ctx.user.id && ctx.user.role !== "admin") {
      return { ok: false, reason: "You raised this request, so another approver must decide it" };
    }
    return { ok: true };
  }

  /** Human-readable preview of exactly what will happen if the request is approved. */
  function payloadView(a) {
    const p = a.payload || {};
    if (["send_email_reply", "send_email"].includes(a.action_type)) {
      return el("div", null,
        ui.kv([["To", Array.isArray(p.to) ? p.to.join(", ") : p.to], ["Subject", p.subject], ["Provider", a.provider ? fmt.humanize(a.provider) : null]]),
        p.body ? el("div", { class: "quote mt-8", text: p.body }) : null);
    }
    if (a.action_type === "create_calendar_event") {
      return ui.kv([["Title", p.title], ["Starts", fmt.dateTime(p.start)], ["Ends", fmt.dateTime(p.end)],
        ["Attendees", (p.attendees || []).join(", ") || "None"], ["Calendar", a.provider ? fmt.humanize(a.provider) : null]]);
    }
    const simple = Object.entries(p).filter(([, v]) => v !== null && typeof v !== "object");
    if (!Object.keys(p).length) return el("p", { class: "small muted", text: "Approving lets the workflow continue to its next step." });
    return simple.length === Object.keys(p).length ? ui.kv(simple.map(([k, v]) => [fmt.humanize(k), String(v)])) : ui.json(p);
  }

  function links(a) {
    const out = [];
    if (a.workflow_run_id) out.push(el("a", { href: `#/workflows?tab=runs&run=${a.workflow_run_id}` }, icon("zap"), ` Workflow run #${a.workflow_run_id}`));
    if (a.entity_type && ENTITY_ROUTES[a.entity_type] && a.entity_id) {
      out.push(el("a", { href: `#/${ENTITY_ROUTES[a.entity_type]}${a.entity_id}` }, icon("link"), ` ${fmt.humanize(a.entity_type)} #${a.entity_id}`));
    }
    return out.length ? el("div", { class: "row small" }, out) : null;
  }

  async function decide(approval, decision, onDone) {
    const approving = decision === "approve";
    const note = await ui.prompt({
      title: approving ? `Approve: ${approval.title}` : `Reject: ${approval.title}`,
      label: approving ? "Note (optional)" : "Reason for rejection",
      placeholder: approving ? "Add context for the audit record" : "Explain why this request is rejected",
      required: !approving, confirmLabel: approving ? "Approve" : "Reject", variant: approving ? "primary" : "danger",
    });
    if (note === null) return;
    const res = await api.post(`/approvals/${approval.id}/${decision}`, { note: note || null });
    const failed = res.execution_status === "failed";
    ui.toast(res.message, failed ? "warning" : approving ? "success" : "info", failed ? 9000 : 5000);
    onDone(res);
  }

  function decisionButtons(a, ctx, onDone, size = "sm") {
    const gate = canDecide(a, ctx);
    if (a.status !== "pending" || !ctx.can("approvals:decide")) return [];
    return [
      ui.button("Reject", { size, variant: "danger", iconName: "x", disabled: !gate.ok, title: gate.reason, onClick: () => decide(a, "reject", onDone) }),
      ui.button("Approve", { size, variant: "primary", iconName: "check", disabled: !gate.ok, title: gate.reason, onClick: () => decide(a, "approve", onDone) }),
    ];
  }

  function openApproval(id, ctx, onChange) {
    const d = ui.drawer({ title: `Approval #${id}`, body: ui.loading() });
    async function load() {
      try {
        const a = await api.get(`/approvals/${id}`);
        d.setTitle(a.title, el("span", { class: "row" }, ui.statusBadge("approval", a.status), ui.statusBadge("risk", a.risk_level),
          el("span", { class: "faint small", text: actionLabel(a.action_type) })));
        const verifyOut = el("div");
        const signature = a.record_hash
          ? el("div", { class: `callout ${a.signature_valid ? "" : "critical"} small` }, icon(a.signature_valid ? "shield" : "alert"),
            el("div", null, el("div", { class: "strong", text: a.signature_valid ? "Signed decision record verified" : "Signature mismatch" }),
              el("div", { class: "mono faint wrap-anywhere", text: a.record_hash })))
          : el("p", { class: "small muted", text: "The record is signed when a decision is made." });
        // Only show the outcome once something ran ("not_executed" is the default for pending and rejected requests).
        const exec = a.execution_status && a.execution_status !== "not_executed"
          ? el("div", { class: `callout ${a.execution_status === "failed" ? "critical" : ""} small` }, icon(a.execution_status === "failed" ? "alert" : "check"),
            el("div", null, el("div", { class: "strong", text: `Execution ${fmt.humanize(a.execution_status).toLowerCase()}` }),
              Object.keys(a.execution_result || {}).length ? el("div", { class: "faint wrap-anywhere", text: Object.entries(a.execution_result)
                .filter(([, v]) => typeof v !== "object").map(([k, v]) => `${fmt.humanize(k)}: ${v}`).join(" · ") }) : null))
          : null;
        d.setBody(el("div", null,
          a.description ? el("p", { class: "muted mb-16", text: a.description }) : null,
          links(a),
          el("div", { class: "section-title", text: "What will happen" }), payloadView(a),
          el("div", { class: "section-title", text: "Request" }),
          ui.kv([["Requested by", a.requested_by_user ? a.requested_by_user.full_name : a.requested_by], ["Requested", fmt.dateTime(a.created_at)],
            ["Action", actionLabel(a.action_type)], ["Risk", fmt.humanize(a.risk_level)]]),
          a.decided_at ? el("div", null, el("div", { class: "section-title", text: "Decision" }),
            ui.kv([["Decision", fmt.humanize(a.status)], ["Decided by", a.decided_by ? a.decided_by.full_name : null],
              ["Decided", fmt.dateTime(a.decided_at)], ["Note", a.decision_note]])) : null,
          exec ? el("div", { class: "mt-12" }, exec) : null,
          el("div", { class: "section-title", text: "Audit signature" }), signature, verifyOut));
        const footer = [];
        if (a.record_hash) footer.push(ui.button("Verify record", { size: "sm", iconName: "shield", onClick: async () => {
          const res = await api.get(`/approvals/${a.id}/verify`);
          ui.clear(verifyOut).appendChild(el("p", { class: "small mt-8", style: { color: res.valid ? "var(--good-text)" : "var(--critical-text)" }, text: res.message }));
        } }));
        footer.push(...decisionButtons(a, ctx, async () => { await load(); onChange(); }));
        d.setFooter(footer);
      } catch (e) { d.setBody(ui.empty("Approval unavailable", e.message, "alert")); }
    }
    load();
    return d;
  }

  window.OpsPilot.pages.approvals = {
    async render(container, params, ctx) {
      const state = { tab: params.get("tab") || "pending", action_type: "", risk_level: "", page: 1 };
      const statsRow = el("div", { class: "kpi-grid" });
      const tabHost = el("div");
      const body = el("div");

      function paintStats(s) {
        const kpis = [
          ui.kpi({ label: "Pending", value: s.pending, iconName: "shield", sub: s.high_risk_pending ? `${s.high_risk_pending} high risk` : "No high-risk requests", subClass: s.high_risk_pending ? "bad" : "good" }),
          ui.kpi({ label: "Oldest pending", value: s.pending ? (s.oldest_pending_hours < 1 ? "< 1h" : `${s.oldest_pending_hours}h`) : "—" }),
          ui.kpi({ label: "Avg decision time", value: s.avg_decision_hours === null ? "—" : `${s.avg_decision_hours}h` }),
          ui.kpi({ label: "Approved", value: s.approved }),
          ui.kpi({ label: "Rejected", value: s.rejected }),
        ];
        if (s.execution_failed) kpis.push(ui.kpi({ label: "Execution failures", value: s.execution_failed, iconName: "alert", subClass: "bad", sub: "Check the decision details" }));
        ui.clear(statsRow).append(...kpis);
      }

      function filters() {
        const action = ui.select([{ value: "", label: "All actions" }, ...Object.entries(ACTION_LABELS).map(([value, label]) => ({ value, label }))], state.action_type);
        const risk = ui.select([{ value: "", label: "Any risk" }, "low", "medium", "high"], state.risk_level);
        action.addEventListener("change", () => { state.action_type = action.value; state.page = 1; refresh(); });
        risk.addEventListener("change", () => { state.risk_level = risk.value; state.page = 1; refresh(); });
        return el("div", { class: "toolbar" }, action, risk);
      }

      function pendingCard(a) {
        return el("div", { class: "card card-pad" },
          el("div", { class: "row between", style: { alignItems: "flex-start" } },
            el("div", { class: "row nowrap", style: { alignItems: "flex-start", minWidth: 0 } },
              el("span", { class: "icon-tile" }, icon(ACTION_ICONS[a.action_type] || "shield")),
              el("div", { style: { minWidth: 0 } }, el("h3", { class: "wrap-anywhere", text: a.title }),
                el("div", { class: "small faint", text: `${actionLabel(a.action_type)} · requested by ${a.requested_by_user ? a.requested_by_user.full_name : a.requested_by} · ${fmt.relative(a.created_at)}` }))),
            ui.statusBadge("risk", a.risk_level)),
          a.description ? el("p", { class: "small muted mt-8", text: a.description }) : null,
          el("div", { class: "mt-12" }, payloadView(a)),
          el("div", { class: "row between mt-16" }, links(a) || el("span"),
            el("div", { class: "row" }, ui.button("Details", { size: "sm", iconName: "eye", onClick: () => openApproval(a.id, ctx, refresh) }),
              decisionButtons(a, ctx, () => refresh()))));
      }

      async function load() {
        const query = { action_type: state.action_type, risk_level: state.risk_level, page: state.page, page_size: state.tab === "pending" ? 50 : 25 };
        if (state.tab === "pending") query.status = "pending";
        else if (state.tab === "history") query.status = "approved,rejected,cancelled";
        const data = await api.get("/approvals", query);
        let list;
        if (state.tab === "pending") {
          list = data.items.length ? el("div", { class: "grid grid-2" }, data.items.map(pendingCard))
            : el("div", { class: "card" }, ui.empty("No pending approvals", "Sensitive actions such as sending email or changing calendars will appear here for review.", "shield"));
        } else {
          list = el("div", { class: "card" }, ui.table({
            columns: [
              { key: "id", label: "#", render: (a) => el("span", { class: "num faint", text: String(a.id) }) },
              { key: "title", label: "Request", render: (a) => el("div", { style: { minWidth: "200px" } }, el("div", { class: "strong", text: a.title }),
                el("div", { class: "small faint", text: actionLabel(a.action_type) })) },
              { key: "status", label: "Status", render: (a) => ui.statusBadge("approval", a.status) },
              { key: "risk", label: "Risk", render: (a) => ui.statusBadge("risk", a.risk_level) },
              { key: "by", label: "Requested by", render: (a) => a.requested_by_user ? a.requested_by_user.full_name : a.requested_by },
              { key: "decided", label: "Decided by", render: (a) => a.decided_by ? a.decided_by.full_name : null },
              { key: "exec", label: "Execution", render: (a) => a.execution_status ? ui.badge(a.execution_status, a.execution_status === "failed" ? "critical" : a.execution_status === "succeeded" ? "good" : "") : null },
              { key: "when", label: "When", render: (a) => fmt.relative(a.decided_at || a.created_at) },
            ],
            rows: data.items, onRowClick: (a) => openApproval(a.id, ctx, refresh),
            emptyTitle: "No requests", emptyText: "Decided requests and their signed records appear here.",
          }));
          if (data.total > data.page_size) list.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; refresh(); } }));
        }
        return el("div", null, filters(), list);
      }

      async function refresh() {
        body.classList.add("page-loading");
        try {
          const [view, s] = await Promise.all([load(), api.get("/approvals/stats")]);
          ui.clear(body).appendChild(view);
          paintStats(s);
          paintTabs(s);
          ctx.refreshCounts();
        } catch (e) { ui.handleError(e); } finally { body.classList.remove("page-loading"); }
      }

      function paintTabs(s) {
        ui.clear(tabHost).appendChild(ui.tabs([
          { key: "pending", label: "Pending", count: s ? s.pending : undefined },
          { key: "history", label: "History" }, { key: "all", label: "All requests" }], state.tab,
        (key) => { state.tab = key; state.page = 1; refresh(); }));
      }

      const stats = await api.get("/approvals/stats");
      const subtitle = stats.can_decide
        ? "Sensitive external actions wait here for a human decision. Every decision is signed and auditable."
        : "Track the sensitive actions you requested and the decisions made on them.";
      container.append(ui.pageHead("Approval Center", subtitle, [ui.button("Refresh", { iconName: "refresh", onClick: refresh })]),
        statsRow, tabHost, body);
      paintStats(stats);
      paintTabs(stats);
      await refresh();
      const openId = Number(params.get("approval"));
      if (openId) openApproval(openId, ctx, refresh);
      const timer = setInterval(() => { if (document.visibilityState === "visible" && !document.querySelector(".overlay, .drawer")) refresh(); }, 30000);
      return () => clearInterval(timer);
    },
  };
})();
