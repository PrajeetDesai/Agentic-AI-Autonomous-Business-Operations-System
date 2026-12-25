/* Settings: profile & password, users, departments, system/AI settings, OAuth integrations and system information. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const ROLES = [{ value: "employee", label: "Employee" }, { value: "manager", label: "Manager" }, { value: "admin", label: "Admin" }];
  const PASSWORD_HINT = "At least 8 characters, with letters and numbers";
  const SETTING_GROUPS = [
    { prefix: "ai.", title: "AI provider", text: "Which model the agents use. Mock AI runs offline without credentials." },
    { prefix: "automation.", title: "Automation", text: "What runs automatically when data arrives or on a schedule." },
    { prefix: "tasks.", title: "Tasks", text: "Duplicate detection, escalation and reminders." },
    { prefix: "monitoring.", title: "Monitoring", text: "Thresholds the Monitoring Agent uses to raise alerts." },
    { prefix: "notifications.", title: "Notifications", text: "Scheduled notifications sent to users." },
    { prefix: "auth.", title: "Access", text: "Account and sign-in policy." },
  ];
  const INTEGRATION_ICONS = { mail: "mail", storage: "file", calendar: "calendar" };

  function section(title, text, ...children) {
    return el("div", { class: "card mb-16" }, el("div", { class: "card-head" }, el("div", null, el("h3", { text: title }), text ? el("p", { text }) : null)),
      el("div", { class: "card-body" }, children));
  }

  // ------------------------------------------------------------------ profile
  function profileTab(ctx) {
    const u = ctx.user;
    const name = el("input", { value: u.full_name, required: true, minlength: 2, maxlength: 150 });
    const job = el("input", { value: u.job_title || "", maxlength: 120 });
    const save = ui.button("Save profile", { variant: "primary", iconName: "check", onClick: async () => {
      if (name.value.trim().length < 2) { ui.toast("Name must be at least 2 characters", "warning"); return; }
      const updated = await api.put("/auth/me", { full_name: name.value.trim(), job_title: job.value.trim() });
      ctx.setUser(updated);
      ui.toast("Profile updated", "success");
    } });
    const current = el("input", { type: "password", autocomplete: "current-password" });
    const next = el("input", { type: "password", autocomplete: "new-password" });
    const confirm = el("input", { type: "password", autocomplete: "new-password" });
    const change = ui.button("Change password", { variant: "primary", iconName: "lock", onClick: async () => {
      if (!current.value || !next.value) { ui.toast("Enter your current and new password", "warning"); return; }
      if (next.value !== confirm.value) { ui.toast("The new passwords do not match", "warning"); return; }
      if (next.value.length < 8 || !/[A-Za-z]/.test(next.value) || !/\d/.test(next.value)) { ui.toast(PASSWORD_HINT, "warning"); return; }
      const res = await api.post("/auth/change-password", { current_password: current.value, new_password: next.value });
      current.value = next.value = confirm.value = "";
      ui.toast(res.message, "success");
    } });
    return el("div", { class: "grid grid-2" },
      section("Profile", "How you appear to colleagues and in audit records",
        el("div", { class: "form-grid" }, ui.field("Full name", name), ui.field("Job title", job),
          ui.field("Email", el("input", { value: u.email, disabled: true })), ui.field("Role", el("input", { value: fmt.humanize(u.role), disabled: true })),
          ui.field("Department", el("input", { value: u.department || "None", disabled: true }), "Ask an administrator to change your role or department", "full")),
        el("div", { class: "row mt-16" }, save)),
      section("Password", PASSWORD_HINT,
        // Own <form> with a hidden username field: without it Chrome's password manager
        // treats the topbar search box as the username and fills the user's email into it.
        el("form", { onSubmit: (e) => { e.preventDefault(); change.click(); } },
          el("input", { type: "text", name: "username", autocomplete: "username", value: u.email, readonly: true, hidden: true, tabindex: "-1", "aria-hidden": "true" }),
          el("div", { class: "form-grid" }, ui.field("Current password", current, null, "full"), ui.field("New password", next), ui.field("Confirm new password", confirm)),
          el("div", { class: "row mt-16" }, change))));
  }

  // ------------------------------------------------------------------ users
  function userDialog(ctx, departments, user, onSaved) {
    const editing = Boolean(user);
    const email = el("input", { type: "email", value: user ? user.email : "", disabled: editing, autocomplete: "off" });
    const name = el("input", { value: user ? user.full_name : "" });
    const job = el("input", { value: user ? user.job_title : "" });
    const role = ui.select(ROLES, user ? user.role : "employee");
    const dept = ui.select([{ value: "", label: "No department" }, ...departments.map((d) => ({ value: d.id, label: d.name }))], user ? user.department_id ?? "" : "");
    const password = el("input", { type: "password", autocomplete: "new-password", placeholder: editing ? "Leave blank to keep the current password" : "" });
    const active = el("input", { type: "checkbox", checked: user ? user.is_active : true });
    const self = user && user.id === ctx.user.id;
    if (self) { role.disabled = true; active.disabled = true; }
    ui.modal({
      title: editing ? `Edit ${user.full_name}` : "Add user", size: "lg",
      body: el("div", { class: "form-grid" }, ui.field("Email", email), ui.field("Full name", name), ui.field("Role", role, self ? "You cannot change your own role" : null),
        ui.field("Department", dept), ui.field("Job title", job), ui.field(editing ? "Reset password" : "Initial password", password, PASSWORD_HINT),
        editing ? el("label", { class: "check" }, active, "Account active") : null),
      actions: [{ label: "Cancel", variant: "ghost" }, { label: editing ? "Save changes" : "Create user", variant: "primary", icon: "check", onClick: async () => {
        if (name.value.trim().length < 2) { ui.toast("Full name must be at least 2 characters", "warning"); return false; }
        if (!editing && !password.value) { ui.toast("Set an initial password", "warning"); return false; }
        const body = { full_name: name.value.trim(), role: role.value, department_id: dept.value ? Number(dept.value) : null, job_title: job.value.trim() };
        if (password.value) body.password = password.value;
        let saved;
        if (editing) {
          if (!self) body.is_active = active.checked; else delete body.role;
          saved = await api.patch(`/users/${user.id}`, body);
        } else {
          saved = await api.post("/users", { ...body, email: email.value.trim() });
        }
        ui.toast(`${saved.full_name} ${editing ? "updated" : "created"}`, "success");
        if (self) ctx.setUser(saved);
        onSaved();
        return true;
      } }],
    });
  }

  async function usersTab(ctx, departments) {
    const state = { search: "", role: "", department_id: "", include_inactive: false };
    const host = el("div");
    const manage = ctx.can("users:manage");
    async function load() {
      try {
        const users = await api.get("/users", state);
        ui.clear(host).appendChild(el("div", { class: "card" }, ui.table({
          columns: [
            { key: "name", label: "User", render: (u) => el("div", { class: "row nowrap" }, el("span", { class: "avatar sm", text: ui.initials(u.full_name) }),
              el("div", null, el("div", { class: "strong", text: u.full_name }), el("div", { class: "small faint", text: u.email }))) },
            { key: "role", label: "Role", render: (u) => ui.badge(u.role, u.role === "admin" ? "accent" : u.role === "manager" ? "good" : "") },
            { key: "department", label: "Department", render: (u) => u.department },
            { key: "job", label: "Job title", render: (u) => u.job_title },
            { key: "open", label: "Open tasks", num: true, render: (u) => String(u.open_tasks) },
            { key: "login", label: "Last sign-in", render: (u) => u.last_login_at ? fmt.relative(u.last_login_at) : "Never" },
            { key: "status", label: "Status", render: (u) => u.is_active ? ui.badge("Active", "good", true) : ui.badge("Inactive", "outline", true) },
            { key: "actions", label: "", class: "actions", render: (u) => manage && u.is_active && u.id !== ctx.user.id ? ui.button("Deactivate", { size: "xs", variant: "danger", onClick: async () => {
              if (!(await ui.confirm({ title: `Deactivate ${u.full_name}?`, message: "They will no longer be able to sign in. Their tasks and history are kept.", confirmLabel: "Deactivate", danger: true }))) return;
              const res = await api.del(`/users/${u.id}`); ui.toast(res.message, "success"); load();
            } }) : null },
          ],
          rows: users, onRowClick: manage ? (u) => userDialog(ctx, departments, u, load) : null, emptyTitle: "No users match",
        })));
      } catch (e) { ui.handleError(e); }
    }
    const search = el("input", { type: "search", class: "search-input", placeholder: "Search name or email", "aria-label": "Search users" });
    search.addEventListener("input", ui.debounce(() => { state.search = search.value.trim(); load(); }, 300));
    const role = ui.select([{ value: "", label: "All roles" }, ...ROLES], "", { "aria-label": "Role" });
    role.addEventListener("change", () => { state.role = role.value; load(); });
    const dept = ui.select([{ value: "", label: "All departments" }, ...departments.map((d) => ({ value: d.id, label: d.name }))], "", { "aria-label": "Department" });
    dept.addEventListener("change", () => { state.department_id = dept.value; load(); });
    const inactive = el("label", { class: "check" }, el("input", { type: "checkbox", onChange: (e) => { state.include_inactive = e.target.checked; load(); } }), "Show inactive");
    const toolbar = el("div", { class: "toolbar" }, search, role, dept, inactive, el("span", { class: "spacer" }),
      manage ? ui.button("Add user", { variant: "primary", iconName: "plus", onClick: () => userDialog(ctx, departments, null, load) }) : null);
    await load();
    return el("div", null, toolbar, host);
  }

  // ------------------------------------------------------------------ departments
  function departmentDialog(dept, onSaved) {
    const name = el("input", { value: dept ? dept.name : "", maxlength: 100 });
    const description = el("textarea", { rows: 3, value: dept ? dept.description : "", maxlength: 500 });
    ui.modal({
      title: dept ? `Edit ${dept.name}` : "Add department",
      body: el("div", { class: "form-grid" }, ui.field("Name", name, null, "full"), ui.field("Description", description, null, "full")),
      actions: [{ label: "Cancel", variant: "ghost" }, { label: dept ? "Save" : "Create", variant: "primary", icon: "check", onClick: async () => {
        if (name.value.trim().length < 2) { ui.toast("Name must be at least 2 characters", "warning"); return false; }
        const body = { name: name.value.trim(), description: description.value.trim() };
        const saved = dept ? await api.patch(`/departments/${dept.id}`, body) : await api.post("/departments", body);
        ui.toast(`Department ${saved.name} saved`, "success");
        onSaved();
        return true;
      } }],
    });
  }

  async function departmentsTab(ctx, reloadDepartments) {
    const host = el("div");
    const manage = ctx.can("departments:manage");
    async function load() {
      try {
        const departments = await reloadDepartments();
        ui.clear(host).appendChild(el("div", { class: "card" }, ui.table({
          columns: [
            { key: "name", label: "Department", render: (d) => el("span", { class: "strong", text: d.name }) },
            { key: "description", label: "Description", render: (d) => el("span", { class: "small muted", text: d.description }) },
            { key: "members", label: "Members", num: true, render: (d) => String(d.member_count) },
            { key: "open", label: "Open tasks", num: true, render: (d) => String(d.open_tasks) },
            { key: "actions", label: "", class: "actions", render: (d) => manage ? el("div", { class: "row", style: { justifyContent: "flex-end" } },
              ui.button("Edit", { size: "xs", onClick: () => departmentDialog(d, load) }),
              ui.button("Delete", { size: "xs", variant: "danger", onClick: async () => {
                if (!(await ui.confirm({ title: `Delete ${d.name}?`, message: "Members are kept but lose this department. Departments with open tasks cannot be deleted.", confirmLabel: "Delete", danger: true }))) return;
                const res = await api.del(`/departments/${d.id}`); ui.toast(res.message, "success"); load();
              } })) : null },
          ],
          rows: departments, emptyTitle: "No departments yet",
        })));
      } catch (e) { ui.handleError(e); }
    }
    await load();
    return el("div", null, manage ? el("div", { class: "toolbar" }, el("span", { class: "spacer" }),
      ui.button("Add department", { variant: "primary", iconName: "plus", onClick: () => departmentDialog(null, load) })) : null, host);
  }

  // ------------------------------------------------------------------ system settings
  async function systemTab(ctx) {
    const data = await api.get("/settings");
    const manage = ctx.can("settings:manage");
    const controls = {};
    const providerInfo = el("div", { class: "mt-8" });

    function control(key, def) {
      let input;
      if (key === "ai.provider") {
        input = ui.select(data.ai_providers.map((p) => ({ value: p.name, label: `${p.label}${p.configured ? "" : " (not configured)"}` })), def.value);
      } else if (def.type === "bool") {
        input = el("input", { type: "checkbox", checked: Boolean(def.value) });
      } else if (def.type === "int" || def.type === "float") {
        const attrs = { type: "number", value: def.value, step: def.type === "float" ? "0.01" : "1" };
        if (key === "tasks.duplicate_threshold") Object.assign(attrs, { min: 0.5, max: 1 });
        else if (key.endsWith("_minutes")) attrs.min = 1;
        else if (key.endsWith("_hours")) attrs.min = 0;
        input = el("input", attrs);
      } else {
        input = el("input", { value: def.value ?? "", maxlength: 120 });
        if (key === "ai.model") input.placeholder = `Default: ${data.default_models[controls["ai.provider"] ? controls["ai.provider"].input.value : data.settings["ai.provider"].value] || ""}`;
      }
      input.disabled = !manage;
      const read = () => def.type === "bool" ? input.checked : def.type === "int" ? parseInt(input.value, 10) : def.type === "float" ? parseFloat(input.value) : input.value.trim();
      controls[key] = { input, read, def };
      const label = fmt.humanize(key.split(".")[1]);
      const reset = manage && JSON.stringify(def.value) !== JSON.stringify(def.default)
        ? el("button", { class: "link-btn small", type: "button", text: "Reset to default", onClick: () => {
          if (def.type === "bool") input.checked = Boolean(def.default); else input.value = def.default;
          input.dispatchEvent(new Event("change"));
        } }) : null;
      if (def.type === "bool") {
        return el("div", { class: "field full" }, el("label", { class: "check" }, input, el("span", null, el("span", { class: "strong", text: label }),
          el("span", { class: "hint", style: { display: "block" }, text: def.description }))), reset);
      }
      const f = ui.field(label, input, def.description);
      if (reset) f.appendChild(reset);
      return f;
    }

    function paintProvider() {
      const name = controls["ai.provider"].input.value;
      const p = data.ai_providers.find((x) => x.name === name) || {};
      controls["ai.model"].input.placeholder = `Default: ${data.default_models[name] || p.default_model || ""}`;
      ui.clear(providerInfo).appendChild(el("div", { class: `callout ${p.configured ? "" : "warn"} small` }, icon(p.configured ? "check" : "alert"),
        el("div", null, el("div", { class: "strong", text: p.configured ? `${p.label} is available` : `${p.label} is not configured` }), el("div", { text: p.message || "" }))));
    }

    const groups = SETTING_GROUPS.map((g) => {
      const keys = Object.keys(data.settings).filter((k) => k.startsWith(g.prefix));
      if (!keys.length) return null;
      const grid = el("div", { class: "form-grid" }, keys.map((k) => control(k, data.settings[k])));
      const extra = [];
      if (g.prefix === "ai.") {
        extra.push(providerInfo);
        if (manage) extra.push(el("div", { class: "row mt-12" }, ui.button("Test AI connection", { iconName: "zap", title: "Runs a live request against the saved provider (save changes first)", onClick: async () => {
          const res = await api.post("/agents/ai/test");
          ui.toast(`${res.ok ? "Connected" : "Failed"}: ${res.message}`, res.ok ? "success" : "error", 8000);
        } }), el("span", { class: "small faint", text: "Tests the saved provider. Credentials are read from environment variables, never stored here." })));
      }
      return section(g.title, g.text, grid, extra);
    });
    controls["ai.provider"].input.addEventListener("change", paintProvider);
    paintProvider();

    const save = manage ? ui.button("Save settings", { variant: "primary", iconName: "check", onClick: async () => {
      const values = {};
      for (const [key, c] of Object.entries(controls)) {
        const v = c.read();
        if ((c.def.type === "int" || c.def.type === "float") && Number.isNaN(v)) { ui.toast(`${fmt.humanize(key.split(".")[1])} must be a number`, "warning"); return; }
        if (JSON.stringify(v) !== JSON.stringify(c.def.value)) values[key] = v;
      }
      if (!Object.keys(values).length) { ui.toast("No changes to save", "info"); return; }
      const res = await api.put("/settings", { values });
      Object.entries(res.settings).forEach(([k, def]) => { if (controls[k]) controls[k].def = def; });
      ui.toast(`${res.message} (${Object.keys(values).length} change${Object.keys(values).length === 1 ? "" : "s"})`, "success");
    } }) : null;
    return el("div", null,
      manage ? null : el("div", { class: "callout mb-16 small" }, icon("info"), el("span", { text: "You can view these settings. Only administrators can change them." })),
      groups, save ? el("div", { class: "sticky-actions" }, save) : null);
  }

  // ------------------------------------------------------------------ integrations
  function eventsDialog() {
    const body = el("div", null, ui.loading());
    ui.modal({ title: "Upcoming calendar events", subtitle: "Read-only view of the next 14 days", size: "lg", body });
    api.get("/integrations/google_calendar/events", { days: 14 }).then((res) => {
      ui.clear(body).appendChild(res.events.length ? ui.table({
        columns: [
          { key: "title", label: "Event", render: (e) => el("div", null, el("div", { class: "strong", text: e.title }), e.location ? el("div", { class: "small faint", text: e.location }) : null) },
          { key: "start", label: "Starts", render: (e) => fmt.dateTime(e.start) },
          { key: "dur", label: "Duration", render: (e) => fmt.duration(ui.parseDate(e.end) - ui.parseDate(e.start)) },
          { key: "att", label: "Attendees", render: (e) => el("span", { class: "small", text: (e.attendees || []).join(", ") || "—" }) },
        ], rows: res.events,
      }) : ui.empty("No upcoming events", "Nothing scheduled in the next 14 days.", "calendar"));
    }).catch((e) => { ui.clear(body).appendChild(ui.empty("Could not load events", e.message, "alert")); });
  }

  async function integrationsTab(ctx, params) {
    const manage = ctx.can("integrations:manage");
    const host = el("div", { class: "grid grid-2" });
    const result = params.get("integration") && params.get("status");
    if (result) {
      const ok = params.get("status") === "connected";
      ui.toast(ok ? `${fmt.humanize(params.get("integration"))} connected through OAuth 2.0` : `Connection failed: ${params.get("message") || "authorization was not completed"}`, ok ? "success" : "error", 8000);
      ctx.setParams({ tab: "integrations" });
    }

    function card(i) {
      const connected = i.status === "connected";
      const actions = [];
      if (manage && !connected) {
        actions.push(ui.button("Connect (mock)", { size: "sm", variant: "primary", iconName: "plug", title: "Use the built-in mock provider with sample data", onClick: async () => {
          const res = await api.post(`/integrations/${i.provider}/connect`, { mode: "mock" }); ui.toast(res.message, "success"); load();
        } }));
        actions.push(ui.button("Connect with OAuth", { size: "sm", iconName: "link", disabled: !i.oauth_configured,
          title: i.oauth_configured ? `Sign in with ${fmt.humanize(i.oauth_provider)} (OAuth 2.0)` : `Set the ${fmt.humanize(i.oauth_provider)} OAuth client ID and secret in the server environment to enable`,
          onClick: async () => {
            const res = await api.post(`/integrations/${i.provider}/connect`, { mode: "live" });
            if (res.authorization_url) window.location.assign(res.authorization_url);
          } }));
      }
      if (connected && (manage || (i.category === "mail" && ctx.can("emails:process")))) {
        actions.push(ui.button(i.category === "calendar" ? "Refresh" : "Sync now", { size: "sm", iconName: "refresh", onClick: async () => {
          const res = await api.post(`/integrations/${i.provider}/sync`); ui.toast(res.message, "success"); load();
        } }));
      }
      if (connected && i.category === "calendar") actions.push(ui.button("View events", { size: "sm", iconName: "calendar", onClick: eventsDialog }));
      if (manage && connected && i.mode === "live" && i.needs_reauth) {
        actions.push(ui.button("Reconnect", { size: "sm", variant: "primary", iconName: "link", title: "Sign in again to grant the write permissions", onClick: async () => {
          const res = await api.post(`/integrations/${i.provider}/connect`, { mode: "live" });
          if (res.authorization_url) window.location.assign(res.authorization_url);
        } }));
      }
      if (manage && connected) {
        actions.push(ui.button("Disconnect", { size: "sm", variant: "danger", onClick: async () => {
          if (!(await ui.confirm({ title: `Disconnect ${i.display_name}?`, message: "Stored tokens are deleted. Imported data stays in AI Business Ops.", confirmLabel: "Disconnect", danger: true }))) return;
          const res = await api.post(`/integrations/${i.provider}/disconnect`); ui.toast(res.message, "success"); load();
        } }));
      }
      const writeSwitch = ui.switchControl(i.access_mode === "read_write", async (on, input) => {
        try {
          const res = await api.patch(`/integrations/${i.provider}`, { access_mode: on ? "read_write" : "read_only" });
          ui.toast(res.message, "success"); load();
        } catch (e) { input.checked = !on; ui.handleError(e); }
      }, "Allow write actions", !manage);
      return el("div", { class: "card card-pad" },
        el("div", { class: "row between", style: { alignItems: "flex-start" } },
          el("div", { class: "row nowrap", style: { alignItems: "flex-start" } }, el("span", { class: "icon-tile" }, icon(INTEGRATION_ICONS[i.category] || "plug")),
            el("div", null, el("h3", { text: i.display_name }), el("div", { class: "small faint", text: `${fmt.humanize(i.category)} · OAuth 2.0 via ${fmt.humanize(i.oauth_provider)}` }))),
          el("div", { class: "row" }, ui.statusBadge("integration", i.status), connected ? ui.badge(i.mode === "mock" ? "Mock" : "Live", i.mode === "mock" ? "outline" : "accent") : null)),
        el("p", { class: "small muted mt-8", text: i.description }),
        el("div", { class: "mt-12" }, ui.kv([
          ["Account", i.account_email], ["Access", i.access_mode === "read_write" ? "Read & write (each write needs approval)" : "Read-only"],
          ["Scopes", (i.scopes || []).length ? el("span", { class: "mono wrap-anywhere", text: i.scopes.join(" ") }) : null],
          ["Last sync", i.last_sync_at ? fmt.relative(i.last_sync_at) : "Never"], ["Connected", i.connected_at ? fmt.dateTime(i.connected_at) : null],
          i.last_error ? ["Last error", el("span", { style: { color: "var(--critical-text)" }, text: i.last_error })] : null])),
        i.needs_reauth && connected ? el("div", { class: "callout warn small mt-12" }, icon("alert"),
          el("span", { text: "Write access was enabled. Reconnect to grant the additional permissions; until then this connection stays read-only." })) : null,
        el("div", { class: "row between mt-16" }, writeSwitch, el("div", { class: "row" }, actions)));
    }

    async function load() {
      try {
        const list = await api.get("/integrations");
        ui.clear(host).append(...list.map(card));
      } catch (e) { ui.handleError(e); }
    }
    await load();
    return el("div", null,
      el("div", { class: "callout mb-16 small" }, icon("shield"), el("div", null,
        el("div", { class: "strong", text: "Read-only by default, approval for every external change" }),
        el("div", { text: "Integrations are optional. Mock providers supply realistic sample data and simulate sends without contacting any external service. Sending email or creating calendar events always goes through the Approval Center; live connections additionally need write access enabled (then reconnect to grant the extra scopes). OAuth tokens are encrypted at rest." }))),
      host);
  }

  // ------------------------------------------------------------------ about
  async function aboutTab(ctx) {
    const info = await api.get("/settings/system-info");
    const s = info.scheduler || {};
    const schedulerBody = el("div");
    const paintScheduler = (sch) => {
      ui.clear(schedulerBody).appendChild(ui.kv([
        ["State", sch.running ? ui.badge("Running", "good", true) : sch.enabled ? ui.badge("Stopped", "warn", true) : ui.badge("Disabled", "", true)],
        ["Interval", `${sch.interval_seconds}s`], ["Last tick", sch.last_tick_at ? fmt.relative(sch.last_tick_at) : "Never"], ["Ticks", sch.tick_count],
        ["Last monitoring check", sch.last_monitoring_at ? fmt.relative(sch.last_monitoring_at) : "Never"],
        ["Last autopilot cycle", sch.last_autopilot_at ? fmt.relative(sch.last_autopilot_at) : "Never"],
        ["Last error", sch.last_error || "None"]]));
    };
    paintScheduler(s);
    const runBtn = ctx.can("settings:manage") ? ui.button("Run scheduler pass now", { iconName: "play", onClick: async () => {
      const res = await api.post("/settings/scheduler/run");
      paintScheduler(res.scheduler);
      const summary = res.summary && typeof res.summary === "object"
        ? Object.entries(res.summary).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${fmt.humanize(k)}: ${v}`).join(" · ") : "";
      ui.toast(`${res.message}${summary ? ` — ${summary}` : ""}`, "success", 7000);
    } }) : null;
    return el("div", { class: "grid grid-2" },
      section("System", "Runtime configuration (read from environment variables)", ui.kv([
        ["Application", `${info.app} ${info.version}`], ["Environment", info.environment], ["Python", info.python], ["Database", info.database],
        ["AI provider", `${fmt.humanize(info.ai_provider)} · ${info.ai_model}`], ["Workflow execution", fmt.humanize(info.workflow_execution)],
        ["Max upload size", `${info.max_upload_mb} MB`], ["Session length", `${info.token_expiry_minutes} minutes`],
        ["Connected integrations", info.connected_integrations.length ? info.connected_integrations.map(fmt.humanize).join(", ") : "None"]])),
      section("Data", "Records currently stored", el("div", { class: "metric-grid" },
        Object.entries(info.counts).map(([k, v]) => el("div", { class: "metric-tile" }, el("small", { text: fmt.humanize(k) }), el("strong", { text: fmt.number(v) }))))),
      section("Scheduler", "Runs monitoring, scheduled workflows, retries, reminders and the autopilot", schedulerBody, runBtn ? el("div", { class: "row mt-16" }, runBtn) : null));
  }

  // ------------------------------------------------------------------ page
  window.OpsPilot.pages.settings = {
    async render(container, params, ctx) {
      let departments = await api.get("/departments");
      const reloadDepartments = async () => { departments = await api.get("/departments"); return departments; };
      const tabs = [{ key: "profile", label: "Profile" }];
      if (ctx.can("users:read")) tabs.push({ key: "users", label: "Users" });
      if (ctx.can("users:read") || ctx.can("departments:manage")) tabs.push({ key: "departments", label: "Departments" });
      if (ctx.can("settings:read")) tabs.push({ key: "system", label: "AI & automation" });
      if (ctx.can("settings:read") || ctx.can("integrations:manage")) tabs.push({ key: "integrations", label: "Integrations" });
      if (ctx.can("settings:read")) tabs.push({ key: "about", label: "System" });
      let active = tabs.some((t) => t.key === params.get("tab")) ? params.get("tab") : "profile";
      const body = el("div");

      async function show(key) {
        active = key;
        body.classList.add("page-loading");
        try {
          let view;
          if (key === "users") view = await usersTab(ctx, departments);
          else if (key === "departments") view = await departmentsTab(ctx, reloadDepartments);
          else if (key === "system") view = await systemTab(ctx);
          else if (key === "integrations") view = await integrationsTab(ctx, params);
          else if (key === "about") view = await aboutTab(ctx);
          else view = profileTab(ctx);
          if (active === key) ui.clear(body).appendChild(view);
        } catch (e) { ui.handleError(e); } finally { body.classList.remove("page-loading"); }
      }

      container.append(ui.pageHead("Settings", "Your profile, people, AI configuration, integrations and system status"),
        ui.tabs(tabs, active, (key) => { ctx.setParams({ tab: key }); show(key); }), body);
      await show(active);
    },
  };
})();
