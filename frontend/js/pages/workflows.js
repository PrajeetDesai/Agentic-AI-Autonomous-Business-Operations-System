/* Workflow Automation: workflow definitions, visual builder, manual runs, run history and run control. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const STEP_STATUS = { completed: "good", skipped: "", failed: "critical", waiting_approval: "warn", rejected: "critical", retry_scheduled: "serious" };
  const TIMELINE_CLASS = { completed: "good", failed: "critical", rejected: "critical", waiting_approval: "warn", retry_scheduled: "warn", skipped: "muted" };

  function triggerText(wf, catalog) {
    if (wf.trigger_type === "event") {
      const ev = catalog.events.find((e) => e.key === wf.trigger_event);
      return `When: ${ev ? ev.label : wf.trigger_event}`;
    }
    if (wf.trigger_type === "schedule") {
      const m = wf.schedule_interval_minutes;
      return `Every ${m % 1440 === 0 ? `${m / 1440} day(s)` : m % 60 === 0 ? `${m / 60} hour(s)` : `${m} minutes`}`;
    }
    return "Manual trigger";
  }

  function conditionText(c, catalog) {
    const op = catalog.operators.find((o) => o.key === c.op);
    const value = ["exists", "not_exists", "is_true", "is_false"].includes(c.op) ? "" : ` ${Array.isArray(c.value) ? c.value.join(", ") : c.value}`;
    return `${c.field} ${op ? op.label : c.op}${value}`;
  }

  function parseValue(raw, op) {
    const text = String(raw ?? "").trim();
    if (["in", "not_in"].includes(op)) return text.split(",").map((s) => s.trim()).filter(Boolean);
    if (text === "true") return true;
    if (text === "false") return false;
    if (text !== "" && !isNaN(Number(text))) return Number(text);
    return text;
  }

  // ------------------------------------------------------------------ builder
  function conditionRow(catalog, cond, onRemove) {
    const field = el("input", { placeholder: "field e.g. email_count", value: cond.field || "" });
    const op = ui.select(catalog.operators.map((o) => ({ value: o.key, label: o.label })), cond.op || "gt");
    const value = el("input", { placeholder: "value", value: cond.value === undefined || cond.value === null ? "" : Array.isArray(cond.value) ? cond.value.join(", ") : String(cond.value) });
    const remove = el("button", { class: "icon-btn", type: "button", "aria-label": "Remove condition", onClick: onRemove }, icon("x"));
    const row = el("div", { class: "cond-row" }, field, op, value, remove);
    row.read = () => (field.value.trim() ? { field: field.value.trim(), op: op.value, value: parseValue(value.value, op.value) } : null);
    return row;
  }

  function paramControl(spec, value) {
    const current = value === undefined ? spec.default : value;
    let control;
    if (spec.type === "select") control = ui.select(spec.options.map((o) => ({ value: o, label: fmt.humanize(o) })), current ?? spec.options[0]);
    else if (spec.type === "boolean") control = el("input", { type: "checkbox", checked: Boolean(current) });
    else if (spec.type === "number") control = el("input", { type: "number", min: 0, value: current ?? "" });
    else if (spec.type === "textarea") control = el("textarea", { rows: 3, value: current ?? "" });
    else control = el("input", { value: current ?? "" });
    const wrap = spec.type === "boolean"
      ? el("label", { class: "check field" }, control, spec.label)
      : ui.field(spec.label, control, spec.hint, spec.type === "textarea" ? "full" : "");
    wrap.read = () => spec.type === "boolean" ? control.checked : spec.type === "number" ? (control.value === "" ? "" : Number(control.value)) : control.value;
    return wrap;
  }

  function stepEditor(catalog, step, index, handlers) {
    const type = catalog.step_types.find((t) => t.key === step.type) || catalog.step_types[0];
    const name = el("input", { value: step.name || type.label });
    const enabled = el("input", { type: "checkbox", checked: step.enabled !== false });
    const requires = el("input", { type: "checkbox", checked: Boolean(step.requires_approval) });
    const onReject = ui.select([{ value: "skip", label: "Skip this step" }, { value: "cancel", label: "Cancel the run" }], step.on_reject || "skip");
    const paramWraps = type.params.map((spec) => ({ spec, wrap: paramControl(spec, (step.params || {})[spec.name]) }));
    const hasCond = Boolean(step.condition);
    const useCond = el("input", { type: "checkbox", checked: hasCond });
    const cond = conditionRow(catalog, step.condition || { field: "", op: "gt", value: 0 }, () => {});
    cond.lastChild.hidden = true;
    cond.hidden = !hasCond;
    useCond.addEventListener("change", () => { cond.hidden = !useCond.checked; });
    const rejectWrap = ui.field("If rejected", onReject);
    rejectWrap.hidden = !(type.sensitive || requires.checked);
    requires.addEventListener("change", () => { rejectWrap.hidden = !(type.sensitive || requires.checked); });

    const node = el("div", { class: "step-item" },
      el("div", { class: "step-head" },
        el("div", { class: "row nowrap" }, el("span", { class: "step-num", text: String(index + 1) }), el("div", null,
          el("div", { class: "strong small", text: type.label }), el("div", { class: "faint small", text: type.description }))),
        el("div", { class: "row nowrap" },
          el("button", { class: "icon-btn", type: "button", "aria-label": "Move up", title: "Move up", disabled: index === 0, onClick: handlers.up }, el("span", { text: "↑" })),
          el("button", { class: "icon-btn", type: "button", "aria-label": "Move down", title: "Move down", disabled: handlers.last, onClick: handlers.down }, el("span", { text: "↓" })),
          el("button", { class: "icon-btn", type: "button", "aria-label": "Remove step", title: "Remove", onClick: handlers.remove }, icon("trash")))),
      el("div", { class: "form-grid mt-12" }, ui.field("Step name", name, null, "full"), paramWraps.map((p) => p.wrap)),
      el("div", { class: "row mt-12" }, el("label", { class: "check" }, enabled, "Enabled"),
        type.sensitive ? el("span", { class: "badge warn" }, icon("lock"), "Always requires approval")
          : el("label", { class: "check" }, requires, "Require human approval first"),
        el("label", { class: "check" }, useCond, "Only run when a condition matches")),
      cond, el("div", { class: "mt-8" }, rejectWrap));
    node.read = () => {
      const params = {};
      paramWraps.forEach(({ spec, wrap }) => {
        const v = wrap.read();
        if (v !== "" && v !== undefined) params[spec.name] = v;
      });
      const out = { id: step.id, type: type.key, name: name.value.trim() || type.label, params, enabled: enabled.checked,
        requires_approval: !type.sensitive && requires.checked, on_reject: onReject.value };
      const c = useCond.checked ? cond.read() : null;
      if (c) out.condition = c;
      return out;
    };
    return node;
  }

  function builderDialog(catalog, workflow, onSaved) {
    const wf = workflow || { name: "", description: "", trigger_type: "manual", conditions: [], steps: [], max_retries: 2, retry_delay_seconds: 30, condition_match: "all", is_active: true };
    let steps = (wf.steps || []).map((s) => ({ ...s }));
    const name = el("input", { value: wf.name });
    const description = el("textarea", { rows: 2, value: wf.description || "" });
    const triggerType = ui.select([{ value: "manual", label: "Manual" }, { value: "event", label: "Event" }, { value: "schedule", label: "Schedule" }], wf.trigger_type);
    const event = ui.select(catalog.events.map((e) => ({ value: e.key, label: e.label })), wf.trigger_event || catalog.events[0].key);
    const interval = el("input", { type: "number", min: 5, value: wf.schedule_interval_minutes || 60 });
    const eventFields = () => "Condition fields: " + ((catalog.events.find((e) => e.key === event.value) || {}).fields || []).join(", ");
    const eventField = ui.field("Event", event, eventFields());
    event.addEventListener("change", () => { eventField.querySelector(".hint").textContent = eventFields(); });
    const intervalField = ui.field("Interval (minutes)", interval, "Minimum 5 minutes");
    const match = ui.select([{ value: "all", label: "All conditions" }, { value: "any", label: "Any condition" }], wf.condition_match || "all");
    const retries = el("input", { type: "number", min: 0, max: 10, value: wf.max_retries });
    const delay = el("input", { type: "number", min: 1, max: 3600, value: wf.retry_delay_seconds });
    const active = el("input", { type: "checkbox", checked: wf.is_active !== false });
    const condList = el("div");
    const conditionRows = [];
    const addCondition = (c) => {
      const row = conditionRow(catalog, c, () => { row.remove(); conditionRows.splice(conditionRows.indexOf(row), 1); });
      conditionRows.push(row);
      condList.appendChild(row);
    };
    (wf.conditions || []).forEach(addCondition);
    const stepList = el("div", { class: "step-list" });
    let editors = [];
    function readSteps() { return editors.map((e) => e.read()); }
    function paintSteps() {
      ui.clear(stepList);
      editors = steps.map((s, i) => stepEditor(catalog, s, i, {
        last: i === steps.length - 1,
        up: () => { steps = readSteps(); [steps[i - 1], steps[i]] = [steps[i], steps[i - 1]]; paintSteps(); },
        down: () => { steps = readSteps(); [steps[i + 1], steps[i]] = [steps[i], steps[i + 1]]; paintSteps(); },
        remove: () => { steps = readSteps(); steps.splice(i, 1); paintSteps(); },
      }));
      editors.forEach((e) => stepList.appendChild(e));
      if (!steps.length) stepList.appendChild(el("p", { class: "faint small", text: "Add at least one step." }));
    }
    const newStepType = ui.select(catalog.step_types.map((t) => ({ value: t.key, label: `${t.label}${t.sensitive ? " (approval)" : ""}` })), catalog.step_types[0].key);
    const addStep = el("button", { class: "btn sm", type: "button" }, icon("plus"), "Add step");
    addStep.addEventListener("click", () => {
      steps = readSteps();
      const type = catalog.step_types.find((t) => t.key === newStepType.value);
      steps.push({ type: type.key, name: type.label, params: {}, enabled: true });
      paintSteps();
    });
    const syncTrigger = () => { eventField.hidden = triggerType.value !== "event"; intervalField.hidden = triggerType.value !== "schedule"; };
    triggerType.addEventListener("change", syncTrigger);
    syncTrigger();
    paintSteps();

    ui.modal({
      title: workflow ? `Edit workflow: ${workflow.name}` : "New workflow", size: "xl",
      body: el("div", null,
        el("div", { class: "form-grid" }, ui.field("Name", name), el("label", { class: "check", style: { marginTop: "22px" } }, active, "Active"),
          ui.field("Description", description, null, "full"), ui.field("Trigger", triggerType), eventField, intervalField),
        el("div", { class: "section-title", text: "Trigger conditions" }),
        el("div", { class: "row mb-8" }, el("span", { class: "small muted", text: "Start the workflow only when" }), el("div", { style: { width: "180px" } }, match), el("span", { class: "small muted", text: "match." })),
        condList,
        el("button", { class: "btn sm", type: "button", onClick: () => addCondition({ field: "", op: "gt", value: 0 }) }, icon("plus"), "Add condition"),
        el("div", { class: "section-title", text: "Steps" }), stepList,
        el("div", { class: "row mt-12" }, el("div", { style: { minWidth: "320px" } }, newStepType), addStep),
        el("div", { class: "section-title", text: "Error handling" }),
        el("div", { class: "form-grid" }, ui.field("Max retries per step", retries), ui.field("Retry delay (seconds)", delay, "Doubles after each failed attempt"))),
      actions: [{ label: "Cancel", variant: "ghost" }, {
        label: workflow ? "Save workflow" : "Create workflow", variant: "primary", icon: "check",
        onClick: async () => {
          const payload = {
            name: name.value.trim(), description: description.value.trim(), is_active: active.checked, trigger_type: triggerType.value,
            trigger_event: triggerType.value === "event" ? event.value : null,
            schedule_interval_minutes: triggerType.value === "schedule" ? Number(interval.value) : null,
            condition_match: match.value, conditions: conditionRows.map((r) => r.read()).filter(Boolean), steps: readSteps(),
            max_retries: Number(retries.value), retry_delay_seconds: Number(delay.value),
          };
          if (!payload.steps.length) { ui.toast("Add at least one step", "warning"); return false; }
          const saved = workflow ? await api.put(`/workflows/${workflow.id}`, payload) : await api.post("/workflows", payload);
          ui.toast(`Workflow “${saved.name}” saved`, "success");
          onSaved();
          return true;
        },
      }],
    });
  }

  // ------------------------------------------------------------------ run detail
  function runActions(run, ctx, onChange, size = "xs") {
    if (!ctx.can("workflows:execute")) return [];
    const call = (action, label) => ui.button(label, { size, onClick: async () => {
      const res = await api.post(`/workflows/runs/${run.id}/${action}`);
      ui.toast(`Run #${run.id} ${fmt.humanize(res.status).toLowerCase()}`, "success");
      onChange();
    } });
    const out = [];
    if (["pending", "running", "retrying", "waiting_approval"].includes(run.status)) out.push(call("pause", "Pause"));
    if (run.status === "paused") out.push(call("resume", "Resume"));
    if (["failed", "retrying"].includes(run.status)) out.push(call("retry", "Retry"));
    if (!["completed", "failed", "cancelled"].includes(run.status)) {
      const cancel = ui.button("Cancel", { size, variant: "danger", onClick: async () => {
        if (!(await ui.confirm({ title: `Cancel run #${run.id}?`, message: "Pending approvals for this run will also be cancelled.", confirmLabel: "Cancel run", danger: true }))) return;
        await api.post(`/workflows/runs/${run.id}/cancel`);
        ui.toast(`Run #${run.id} cancelled`, "success");
        onChange();
      } });
      out.push(cancel);
    }
    return out;
  }

  function openRun(runId, ctx, onChange) {
    const d = ui.drawer({ title: `Run #${runId}`, body: ui.loading() });
    async function load() {
      try {
        const run = await api.get(`/workflows/runs/${runId}`);
        d.setTitle(`Run #${run.id} · ${run.workflow_name}`, el("span", { class: "row" }, ui.statusBadge("run", run.status),
          el("span", { class: "faint small", text: `${fmt.humanize(run.trigger_source)} · ${fmt.dateTime(run.created_at)}` })));
        const steps = el("ul", { class: "timeline" }, (run.step_results || []).map((s) => el("li", { class: TIMELINE_CLASS[s.status] || "" },
          el("div", { class: "row between" }, el("span", { class: "strong small", text: `${s.index + 1}. ${s.name}` }), ui.badge(s.status, STEP_STATUS[s.status] || "")),
          s.reason ? el("div", { class: "small muted", text: s.reason }) : null,
          s.error ? el("div", { class: "small", style: { color: "var(--critical-text)" }, text: s.error }) : null,
          s.approval_id ? el("a", { class: "small", href: `#/approvals?approval=${s.approval_id}`, text: `Approval #${s.approval_id}` }) : null,
          s.output && Object.keys(s.output).length ? el("div", { class: "small muted wrap-anywhere", text: Object.entries(s.output).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${fmt.humanize(k)}: ${v}`).join(" · ") }) : null,
          el("div", { class: "meta", text: [s.duration_ms !== undefined ? fmt.duration(s.duration_ms) : null, s.attempts ? `attempt ${s.attempts}` : null].filter(Boolean).join(" · ") }))));
        d.setBody(el("div", null,
          el("div", { class: "kpi-grid" }, ui.kpi({ label: "Progress", value: `${Math.min(run.current_step, run.total_steps)}/${run.total_steps}` }),
            ui.kpi({ label: "Duration", value: fmt.duration(run.duration_ms) }), ui.kpi({ label: "Retries", value: run.total_retries })),
          run.error ? el("div", { class: `callout ${run.status === "failed" ? "critical" : "warn"} small mb-16` }, icon("alert"), el("span", { text: run.error })) : null,
          run.next_retry_at ? el("p", { class: "small muted mb-16", text: `Next retry ${fmt.relative(run.next_retry_at)}` }) : null,
          el("div", { class: "section-title", text: "Steps" }), run.step_results.length ? steps : el("p", { class: "faint small", text: "No steps executed yet." }),
          el("div", { class: "section-title", text: "Run context" }), ui.json(run.context)));
        d.setFooter([ui.button("Refresh", { size: "sm", iconName: "refresh", onClick: load }), ...runActions(run, ctx, async () => { await load(); onChange(); }, "sm")]);
      } catch (e) { d.setBody(ui.empty("Run unavailable", e.message, "alert")); }
    }
    load();
  }

  // ------------------------------------------------------------------ page
  window.OpsPilot.pages.workflows = {
    async render(container, params, ctx) {
      const [catalog, stats] = await Promise.all([api.get("/workflows/catalog"), api.get("/workflows/stats")]);
      const state = { tab: params.get("tab") || "workflows", workflowId: Number(params.get("workflow")) || "", status: "", page: 1 };
      const statsRow = el("div", { class: "kpi-grid" });
      const body = el("div");
      let timer = null;

      function paintStats(s) {
        ui.clear(statsRow).append(
          ui.kpi({ label: "Active workflows", value: `${s.active_workflows}/${s.workflows}`, iconName: "zap" }),
          ui.kpi({ label: "Runs (7 days)", value: s.runs_7d }),
          ui.kpi({ label: "Success rate", value: fmt.pct(s.success_rate), sub: `${s.failed_7d} failed`, subClass: s.failed_7d ? "bad" : "good" }),
          ui.kpi({ label: "In flight", value: s.active_runs }),
          ui.kpi({ label: "Awaiting approval", value: s.waiting_approval, iconName: "shield" }),
          ui.kpi({ label: "Avg duration", value: fmt.duration(s.avg_duration_ms) }));
      }

      function workflowCard(wf) {
        const s = wf.stats || {};
        const actions = [];
        if (ctx.can("workflows:execute")) actions.push(ui.button("Run now", { size: "sm", variant: "primary", iconName: "play", disabled: !wf.is_active,
          title: wf.is_active ? "" : "Activate the workflow to run it", onClick: async () => {
            const res = await api.post(`/workflows/${wf.id}/run`, { context: {} });
            ui.toast(res.message, "success");
            await refresh();
            openRun(res.run.id, ctx, refresh);
          } }));
        actions.push(ui.button("Runs", { size: "sm", iconName: "clock", onClick: () => { state.tab = "runs"; state.workflowId = wf.id; state.page = 1; paintTabs(); refresh(); } }));
        if (ctx.can("workflows:manage")) {
          actions.push(ui.button("Edit", { size: "sm", iconName: "edit", onClick: () => builderDialog(catalog, wf, refresh) }));
          if (!wf.is_builtin) actions.push(ui.button("Delete", { size: "sm", variant: "danger", iconName: "trash", onClick: async () => {
            if (!(await ui.confirm({ title: "Delete workflow?", message: `“${wf.name}” and its run history will be deleted.`, confirmLabel: "Delete", danger: true }))) return;
            await api.del(`/workflows/${wf.id}`); ui.toast("Workflow deleted", "success"); refresh();
          } }));
        }
        const toggle = ui.switchControl(wf.is_active, async (checked, input) => {
          try { await api.post(`/workflows/${wf.id}/toggle`); ui.toast(`Workflow ${checked ? "activated" : "deactivated"}`, "success"); refresh(); }
          catch (e) { input.checked = !checked; ui.handleError(e); }
        }, wf.is_active ? "Active" : "Inactive", !ctx.can("workflows:manage"));
        return el("div", { class: "card card-pad", dataset: { workflowId: wf.id } },
          el("div", { class: "row between", style: { alignItems: "flex-start" } },
            el("div", { style: { minWidth: 0, flex: 1 } }, el("div", { class: "row" }, el("h3", { text: wf.name }), wf.is_builtin ? ui.badge("Built-in", "accent") : ui.badge("Custom", "")),
              el("p", { class: "muted small mt-8", text: wf.description })), toggle),
          el("div", { class: "row mt-12 small" }, el("span", { class: "chip" }, icon(wf.trigger_type === "schedule" ? "clock" : wf.trigger_type === "event" ? "zap" : "play"), triggerText(wf, catalog)),
            wf.conditions.map((c) => el("span", { class: "chip", text: `if ${conditionText(c, catalog)}` }))),
          el("div", { class: "row mt-12" }, wf.steps.map((step, i) => [i ? el("span", { class: "faint", text: "→" }) : null,
            el("span", { class: "chip", title: step.type }, catalog.step_types.find((t) => t.key === step.type && t.sensitive) || step.requires_approval ? icon("lock") : null,
              step.enabled === false ? el("s", { text: step.name }) : step.name)])),
          el("div", { class: "agent-stats" },
            el("div", null, el("small", { text: "Runs" }), el("strong", { text: String(s.total_runs || 0) })),
            el("div", null, el("small", { text: "Success rate" }), el("strong", { text: fmt.pct(s.success_rate) })),
            el("div", null, el("small", { text: wf.trigger_type === "schedule" ? "Next run" : "Last run" }),
              el("strong", { class: "small", text: wf.trigger_type === "schedule" && wf.is_active ? fmt.relative(wf.next_run_at) : fmt.relative(wf.last_run_at) }))),
          el("div", { class: "row mt-16", style: { justifyContent: "flex-end" } }, actions));
      }

      async function loadWorkflows() {
        const list = await api.get("/workflows");
        return el("div", { class: "grid grid-2" }, list.map(workflowCard));
      }

      async function loadRuns() {
        const [workflows, data] = await Promise.all([api.get("/workflows"),
          api.get("/workflows/runs", { workflow_id: state.workflowId, status: state.status, page: state.page, page_size: 20 })]);
        const wfSel = ui.select([{ value: "", label: "All workflows" }, ...workflows.map((w) => ({ value: w.id, label: w.name }))], state.workflowId);
        const statusSel = ui.select([{ value: "", label: "All statuses" }, "pending", "running", "waiting_approval", "paused", "retrying", "completed", "failed", "cancelled"], state.status);
        wfSel.addEventListener("change", () => { state.workflowId = wfSel.value; state.page = 1; refresh(); });
        statusSel.addEventListener("change", () => { state.status = statusSel.value; state.page = 1; refresh(); });
        const card = el("div", { class: "card" }, ui.table({
          columns: [
            { key: "id", label: "Run", render: (r) => el("span", { class: "strong num", text: `#${r.id}` }) },
            { key: "workflow", label: "Workflow", render: (r) => r.workflow_name },
            { key: "status", label: "Status", render: (r) => ui.statusBadge("run", r.status) },
            { key: "progress", label: "Progress", render: (r) => el("div", { style: { minWidth: "120px" } },
              el("div", { class: "small faint", text: r.current_step_name && r.status !== "completed" ? `${Math.min(r.current_step + 1, r.total_steps)}/${r.total_steps} · ${r.current_step_name}` : `${Math.min(r.current_step, r.total_steps)}/${r.total_steps} steps` }),
              el("div", { class: `meter ${r.status === "failed" ? "critical" : r.status === "completed" ? "good" : ""}` }, el("span", { style: { width: `${r.total_steps ? Math.min(100, (r.current_step / r.total_steps) * 100) : 0}%` } }))) },
            { key: "trigger", label: "Trigger", render: (r) => fmt.humanize(r.trigger_source) },
            { key: "created", label: "Started", render: (r) => fmt.relative(r.created_at) },
            { key: "duration", label: "Duration", num: true, render: (r) => fmt.duration(r.duration_ms) },
            { key: "actions", label: "", class: "actions", render: (r) => el("div", { class: "row", style: { justifyContent: "flex-end" } }, runActions(r, ctx, refresh)) },
          ],
          rows: data.items, onRowClick: (r) => openRun(r.id, ctx, refresh), emptyTitle: "No runs yet", emptyText: "Run a workflow or wait for its trigger.",
        }));
        if (data.total > data.page_size) card.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; refresh(); } }));
        const hasActive = data.items.some((r) => ["pending", "running", "retrying"].includes(r.status));
        clearInterval(timer);
        if (hasActive) timer = setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 5000);
        return el("div", null, el("div", { class: "toolbar" }, wfSel, statusSel), card);
      }

      async function refresh() {
        body.classList.add("page-loading");
        try {
          const [view, s] = await Promise.all([state.tab === "runs" ? loadRuns() : loadWorkflows(), api.get("/workflows/stats")]);
          ui.clear(body).appendChild(view);
          paintStats(s);
        } catch (e) { ui.handleError(e); } finally { body.classList.remove("page-loading"); }
      }

      const tabHost = el("div");
      function paintTabs() {
        ui.clear(tabHost).appendChild(ui.tabs([{ key: "workflows", label: "Workflows" }, { key: "runs", label: "Run history" }], state.tab,
          (key) => { state.tab = key; if (key === "workflows") clearInterval(timer); refresh(); }));
      }
      const actions = [ui.button("Refresh", { iconName: "refresh", onClick: refresh })];
      if (ctx.can("workflows:manage")) actions.push(ui.button("New workflow", { variant: "primary", iconName: "plus", onClick: () => builderDialog(catalog, null, refresh) }));
      container.append(ui.pageHead("Workflow Automation", "Event, schedule and manual workflows executed by the Workflow Agent with retries and approval gates", actions),
        statsRow, tabHost, body);
      paintStats(stats);
      paintTabs();
      await refresh();
      const runParam = Number(params.get("run"));
      if (runParam) openRun(runParam, ctx, refresh);
      const workflowParam = Number(params.get("workflow"));
      if (workflowParam && state.tab === "workflows") {
        const card = body.querySelector(`[data-workflow-id="${workflowParam}"]`);
        if (card) { card.classList.add("highlight"); card.scrollIntoView({ block: "center", behavior: "smooth" }); }
      }
      return () => clearInterval(timer);
    },
  };
})();
