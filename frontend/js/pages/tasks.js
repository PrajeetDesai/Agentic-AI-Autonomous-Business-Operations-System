/* Task Management: Kanban board and table, task drawer with history/comments, duplicate-aware creation. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const COLUMNS = [
    { key: "todo", label: "To do" }, { key: "in_progress", label: "In progress" },
    { key: "review", label: "Review" }, { key: "done", label: "Done" },
  ];
  const STATUSES = ["todo", "in_progress", "review", "done", "cancelled"];
  const PRIORITIES = ["low", "medium", "high", "critical"];
  const SOURCE_ICONS = { email: "mail", document: "file", workflow: "zap", agent: "cpu", manual: "user" };
  const OPEN = ["todo", "in_progress", "review"];

  function canEdit(task, ctx) {
    if (ctx.can("tasks:update_all")) return true;
    return ctx.can("tasks:update_own") && (task.assignee_id === ctx.user.id || task.created_by_id === ctx.user.id);
  }

  function taskForm(task, lookups, ctx, editable) {
    const canAssign = ctx.can("tasks:assign");
    const title = el("input", { name: "title", value: task.title || "", maxlength: 255, disabled: !editable });
    const description = el("textarea", { name: "description", rows: 4, value: task.description || "", disabled: !editable });
    const status = ui.select(STATUSES, task.status || "todo", { name: "status", disabled: !editable });
    const priority = ui.select(PRIORITIES, task.base_priority || "medium", { name: "base_priority", disabled: !editable });
    const due = el("input", { type: "datetime-local", name: "due_date", value: fmt.toLocalInput(task.due_date), disabled: !editable });
    const assignableUsers = canAssign ? lookups.users : lookups.users.filter((u) => u.id === ctx.user.id || u.id === task.assignee_id);
    const assignee = ui.select([{ value: "", label: "Unassigned" }, ...assignableUsers.map((u) => ({ value: u.id, label: `${u.full_name}${u.department ? " · " + u.department : ""}` }))],
      task.assignee_id || "", { name: "assignee_id", disabled: !editable });
    const department = ui.select([{ value: "", label: "No department" }, ...lookups.departments.map((d) => ({ value: d.id, label: d.name }))],
      task.department_id || "", { name: "department_id", disabled: !editable || !canAssign });
    const tags = el("input", { name: "tags", value: (task.tags || []).join(", "), placeholder: "comma, separated", disabled: !editable });
    const hours = el("input", { type: "number", name: "estimated_hours", min: 0, step: 0.5, value: task.estimated_hours ?? "", disabled: !editable });
    const form = el("form", { class: "form-grid", novalidate: true },
      ui.field("Title", title, null, "full"), ui.field("Description", description, null, "full"),
      task.id ? ui.field("Status", status) : null, ui.field("Base priority", priority, "Combined with deadlines and urgency into the 0–100 score"),
      ui.field("Due date", due), ui.field("Assignee", assignee, canAssign ? null : "You can assign tasks to yourself"),
      ui.field("Department", department), ui.field("Estimated hours", hours), ui.field("Tags", tags, null, "full"));
    form.read = () => {
      const tagList = tags.value.split(",").map((t) => t.trim()).filter(Boolean);
      const data = {
        title: title.value.trim(), description: description.value, base_priority: priority.value,
        due_date: fmt.fromLocalInput(due.value), assignee_id: assignee.value ? Number(assignee.value) : null,
        department_id: department.value ? Number(department.value) : null, tags: tagList,
        estimated_hours: hours.value === "" ? null : Number(hours.value),
      };
      if (task.id) data.status = status.value;
      return data;
    };
    return form;
  }

  function changedFields(original, data) {
    const out = {};
    Object.entries(data).forEach(([key, value]) => {
      let before = original[key];
      if (key === "due_date") {
        const a = before ? new Date(ui.parseDate(before)).getTime() : null;
        const b = value ? new Date(value).getTime() : null;
        if (a !== b) out[key] = value;
        return;
      }
      if (key === "tags") { if ((before || []).join(",") !== value.join(",")) out[key] = value; return; }
      if (before === undefined) before = null;
      if (before !== value && !(before === "" && value === null)) out[key] = value;
    });
    return out;
  }

  function newTaskDialog(lookups, ctx, onCreated) {
    const form = taskForm({ base_priority: "medium", assignee_id: ctx.can("tasks:assign") ? null : null }, lookups, ctx, true);
    const dupBox = el("div", { hidden: true, class: "mt-16" });
    let force = false;
    ui.modal({
      title: "New task", size: "lg", body: el("div", null, form, dupBox),
      actions: [{ label: "Cancel", variant: "ghost" }, {
        label: "Create task", variant: "primary", icon: "plus",
        onClick: async (layer) => {
          const data = form.read();
          if (data.title.length < 3) { ui.toast("Title must be at least 3 characters", "warning"); return false; }
          try {
            const task = await api.post("/tasks", { ...data, force });
            ui.toast("Task created", "success");
            onCreated(task.id);
            return true;
          } catch (e) {
            if (e.status === 409 && e.data && e.data.detail && e.data.detail.duplicates) {
              ui.clear(dupBox).append(el("div", { class: "callout warn" }, icon("copy"), el("div", null,
                el("div", { class: "strong", text: "This looks like an existing task." }),
                el("ul", { class: "bullets small mt-8" }, e.data.detail.duplicates.map((d) => el("li", null,
                  el("a", { href: `#/tasks?task=${d.id}`, onClick: () => layer.close(), text: d.title }),
                  el("span", { class: "faint", text: ` · ${fmt.humanize(d.status)} · ${Math.round(d.similarity * 100)}% similar` })))),
                el("div", { class: "small mt-8", text: "Click “Create task” again to create it anyway." }))));
              dupBox.hidden = false;
              force = true;
              return false;
            }
            throw e;
          }
        },
      }],
    });
  }

  function duplicatesDialog() {
    const body = el("div", null, ui.loading("Scanning open tasks…"));
    ui.modal({ title: "Possible duplicate tasks", size: "lg", body, actions: [{ label: "Close" }] });
    api.get("/tasks/duplicates").then((data) => {
      ui.clear(body);
      if (!data.pairs.length) { body.appendChild(ui.empty("No duplicates found", "Open tasks are all sufficiently different.", "check")); return; }
      body.appendChild(ui.table({
        columns: [
          { key: "a", label: "Task", render: (p) => el("a", { href: `#/tasks?task=${p.task_a.id}`, text: p.task_a.title }) },
          { key: "b", label: "Possible duplicate", render: (p) => el("a", { href: `#/tasks?task=${p.task_b.id}`, text: p.task_b.title }) },
          { key: "s", label: "Similarity", num: true, render: (p) => `${Math.round(p.similarity * 100)}%` },
        ],
        rows: data.pairs,
      }));
    }).catch((e) => { ui.clear(body).appendChild(ui.empty("Scan failed", e.message, "alert")); });
  }

  function openTask(id, lookups, ctx, onChange) {
    const d = ui.drawer({ title: "Loading…", body: ui.loading(), onClose: () => ctx.setParams({}) });
    async function load() {
      let task;
      try { task = await api.get(`/tasks/${id}`); } catch (e) { d.setTitle("Task unavailable"); d.setBody(ui.empty("Could not open the task", e.message, "alert")); return; }
      const editable = canEdit(task, ctx);
      d.setTitle(task.title, el("span", { class: "row" }, ui.statusBadge("task", task.status), ui.priorityScore(task.priority_score),
        ui.statusBadge("priority", task.priority), task.escalated ? ui.badge(`Escalated L${task.escalation_level}`, "critical", true) : null));
      const form = taskForm(task, lookups, ctx, editable);
      const comment = el("textarea", { rows: 2, placeholder: "Add a comment…" });
      const commentBtn = ui.button("Comment", { size: "sm", onClick: async () => {
        if (!comment.value.trim()) return;
        await api.post(`/tasks/${task.id}/comments`, { text: comment.value.trim() });
        comment.value = "";
        await load();
      } });
      const factors = (task.priority_factors || []).length ? el("table", { class: "table" }, el("tbody", null, task.priority_factors.map((f) =>
        el("tr", null, el("td", { class: "small", text: f.label }), el("td", { class: "num small", text: `${f.points > 0 ? "+" : ""}${f.points}` })))))
        : el("p", { class: "faint small", text: "No factors recorded." });
      const historyNodes = (task.history || []).map((h) => {
        const cls = h.action === "escalated" ? "critical" : h.action === "commented" ? "muted" : h.action === "status_changed" && h.new_value === "done" ? "good" : "";
        let text = fmt.humanize(h.action);
        if (h.field && (h.old_value || h.new_value)) text += `: ${h.old_value ? fmt.humanize(h.old_value) : "—"} → ${h.new_value ? fmt.humanize(h.new_value) : "—"}`;
        return el("li", { class: cls }, el("div", { class: "small" }, el("span", { class: "strong", text: h.actor }), ` ${text}`),
          h.note ? el("div", { class: `small ${h.action === "commented" ? "" : "muted"} wrap-anywhere`, text: h.note }) : null,
          el("div", { class: "meta", text: fmt.dateTime(h.created_at) }));
      });
      d.setBody(el("div", null,
        !editable ? el("div", { class: "callout mb-16 small" }, icon("lock"), el("span", { text: "You can view this task but not edit it." })) : null,
        form,
        el("div", { class: "grid grid-2 mt-16" },
          el("div", null, el("div", { class: "section-title", style: { marginTop: 0 }, text: `Priority score ${task.priority_score}/100` }), factors),
          el("div", null, el("div", { class: "section-title", style: { marginTop: 0 }, text: "Details" }), ui.kv([
            ["Source", task.source_label ? el("span", null, icon(SOURCE_ICONS[task.source] || "user"), " ",
              el("a", { href: task.source === "email" ? `#/emails?email=${task.source_id}` : `#/documents?document=${task.source_id}`, text: task.source_label })) : fmt.humanize(task.source)],
            ["Created by", task.created_by], ["Created", fmt.dateTime(task.created_at)], ["Started", fmt.dateTime(task.started_at)],
            ["Completed", fmt.dateTime(task.completed_at)], ["Due", ui.dueLabel(task.due_date, OPEN.includes(task.status))],
          ]))),
        el("div", { class: "section-title", text: "Comments & history" }),
        el("div", { class: "row nowrap mb-16", style: { alignItems: "flex-end" } }, comment, commentBtn),
        historyNodes.length ? el("ul", { class: "timeline" }, historyNodes) : el("p", { class: "faint small", text: "No history yet." })));

      const footer = [];
      if (ctx.can("tasks:delete")) {
        footer.push(ui.button("Delete", { size: "sm", variant: "danger", iconName: "trash", onClick: async () => {
          if (!(await ui.confirm({ title: "Delete task?", message: `“${task.title}” and its history will be removed.`, confirmLabel: "Delete", danger: true }))) return;
          await api.del(`/tasks/${task.id}`); ui.toast("Task deleted", "success"); d.close(); onChange();
        } }));
      }
      if (ctx.can("tasks:assign") && OPEN.includes(task.status)) {
        footer.push(ui.button("Auto-assign", { size: "sm", iconName: "users", onClick: async () => {
          const res = await api.post(`/tasks/${task.id}/assign`, { auto: true });
          ui.toast(`Assigned to ${res.assignee ? res.assignee.full_name : res.department || "department"}`, "success");
          await load(); onChange();
        } }));
      }
      if (editable) {
        footer.push(ui.button("Save changes", { size: "sm", variant: "primary", iconName: "check", onClick: async () => {
          const changes = changedFields(task, form.read());
          if (!Object.keys(changes).length) { ui.toast("No changes to save", "info"); return; }
          await api.patch(`/tasks/${task.id}`, changes);
          ui.toast("Task updated", "success");
          await load(); onChange();
        } }));
      }
      d.setFooter(footer);
    }
    load();
  }

  function taskCard(task, onOpen) {
    const card = el("div", { class: "task-card", draggable: "true", tabindex: 0, dataset: { id: task.id } },
      el("div", { class: "row between nowrap", style: { alignItems: "flex-start" } }, el("div", { class: "t-title", text: task.title }), ui.priorityScore(task.priority_score)),
      el("div", { class: "t-meta" }, ui.statusBadge("priority", task.priority), task.escalated ? ui.badge("Escalated", "critical") : null,
        icon(SOURCE_ICONS[task.source] || "user"), el("span", { text: task.department || "No department" })),
      el("div", { class: "t-foot" }, ui.dueLabel(task.due_date, OPEN.includes(task.status)),
        task.assignee ? el("span", { class: "avatar", title: task.assignee.full_name, text: ui.initials(task.assignee.full_name) })
          : el("span", { class: "faint small", text: "Unassigned" })));
    card.addEventListener("click", () => onOpen(task.id));
    card.addEventListener("keydown", (e) => { if (e.key === "Enter") onOpen(task.id); });
    card.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", String(task.id)); card.classList.add("dragging"); });
    card.addEventListener("dragend", () => card.classList.remove("dragging"));
    return card;
  }

  window.OpsPilot.pages.tasks = {
    async render(container, params, ctx) {
      const [users, departments, stats] = await Promise.all([api.get("/users/assignable"), api.get("/departments"), api.get("/tasks/stats")]);
      const lookups = { users, departments };
      const state = {
        view: localStorage.getItem("opspilot.taskView") || "board", search: "", priority: "", department_id: "", assignee: params.get("assignee") || "",
        status: "", overdue: params.get("filter") === "overdue" || params.get("overdue") === "1", sort: "priority_score", order: "desc", page: 1,
      };
      const statsRow = el("div", { class: "kpi-grid" });
      const content = el("div");

      function paintStats(s) {
        ui.clear(statsRow).append(
          ui.kpi({ label: "Open tasks", value: s.open, iconName: "tasks" }),
          ui.kpi({ label: "Overdue", value: s.overdue, subClass: s.overdue ? "bad" : "good", sub: s.overdue ? "Past their deadline" : "None overdue" }),
          ui.kpi({ label: "Unassigned", value: s.unassigned }),
          ui.kpi({ label: "Escalated", value: s.escalated }),
          ui.kpi({ label: "Assigned to me", value: s.mine, iconName: "user" }),
          ui.kpi({ label: "Completed", value: s.by_status.done, iconName: "check" }));
      }

      const open = (id) => { ctx.setParams({ task: id }); openTask(id, lookups, ctx, refresh); };

      async function loadBoard() {
        const data = await api.get("/tasks/board", { priority: state.priority, department_id: state.department_id, assignee: state.assignee, search: state.search });
        const board = el("div", { class: "board" });
        COLUMNS.forEach((col) => {
          let tasks = data.columns[col.key];
          if (state.overdue) tasks = tasks.filter((t) => t.is_overdue);
          const body = el("div", { class: "column-body" }, tasks.length ? tasks.map((t) => taskCard(t, open)) : el("p", { class: "faint small", style: { padding: "8px 4px" }, text: "No tasks" }));
          const column = el("div", { class: "column", dataset: { status: col.key } },
            el("div", { class: "column-head" }, el("span", { text: col.label }), el("span", { class: "count", text: String(tasks.length) })), body);
          column.addEventListener("dragover", (e) => { e.preventDefault(); column.classList.add("drop-target"); });
          column.addEventListener("dragleave", (e) => { if (!column.contains(e.relatedTarget)) column.classList.remove("drop-target"); });
          column.addEventListener("drop", async (e) => {
            e.preventDefault();
            column.classList.remove("drop-target");
            const id = Number(e.dataTransfer.getData("text/plain"));
            const task = Object.values(data.columns).flat().find((t) => t.id === id);
            if (!task || task.status === col.key) return;
            if (!canEdit(task, ctx)) { ui.toast("You cannot change the status of this task", "warning"); return; }
            try {
              await api.patch(`/tasks/${id}`, { status: col.key });
              ui.toast(`Moved to ${col.label}`, "success", 2500);
              refresh();
            } catch (err) { ui.handleError(err); }
          });
          board.appendChild(column);
        });
        return board;
      }

      async function loadTable() {
        const data = await api.get("/tasks", { page: state.page, page_size: 25, sort: state.sort, order: state.order, status: state.status,
          priority: state.priority, department_id: state.department_id, assignee: state.assignee, search: state.search, overdue: state.overdue || undefined });
        const card = el("div", { class: "card" }, ui.table({
          columns: [
            { key: "title", label: "Task", sortable: true, render: (t) => el("div", null, el("div", { class: "strong", text: t.title }),
              el("div", { class: "faint small" }, icon(SOURCE_ICONS[t.source] || "user"), ` ${fmt.humanize(t.source)}${t.tags.length ? " · " + t.tags.join(", ") : ""}`)) },
            { key: "status", label: "Status", sortable: true, render: (t) => ui.statusBadge("task", t.status) },
            { key: "priority_score", label: "Score", sortable: true, num: true, render: (t) => ui.priorityScore(t.priority_score) },
            { key: "priority", label: "Priority", render: (t) => ui.statusBadge("priority", t.priority) },
            { key: "due_date", label: "Due", sortable: true, render: (t) => ui.dueLabel(t.due_date, OPEN.includes(t.status)) },
            { key: "assignee", label: "Assignee", render: (t) => t.assignee ? t.assignee.full_name : el("span", { class: "faint", text: "Unassigned" }) },
            { key: "department", label: "Department", render: (t) => t.department || "—" },
            { key: "updated_at", label: "Updated", sortable: true, render: (t) => fmt.relative(t.updated_at) },
          ],
          rows: data.items, onRowClick: (t) => open(t.id), sort: { key: state.sort, order: state.order },
          onSort: (key) => { if (state.sort === key) state.order = state.order === "asc" ? "desc" : "asc"; else { state.sort = key; state.order = key === "title" ? "asc" : "desc"; } refresh(); },
          emptyTitle: "No tasks match", emptyText: "Adjust the filters or create a task.",
        }));
        if (data.total > data.page_size) card.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; refresh(); } }));
        return card;
      }

      async function refresh() {
        content.classList.add("page-loading");
        try {
          const [view, s] = await Promise.all([state.view === "board" ? loadBoard() : loadTable(), api.get("/tasks/stats")]);
          ui.clear(content).appendChild(view);
          paintStats(s);
          statusSel.hidden = state.view === "board";
        } catch (e) { ui.handleError(e); } finally { content.classList.remove("page-loading"); }
      }

      // toolbar
      const viewToggle = el("div", { class: "btn-group", role: "group", "aria-label": "View" });
      [["board", "Board", "columns"], ["table", "Table", "list"]].forEach(([key, label, ic]) => {
        const b = el("button", { type: "button", class: state.view === key ? "active" : "" }, icon(ic), ` ${label}`);
        b.addEventListener("click", () => {
          state.view = key; localStorage.setItem("opspilot.taskView", key);
          viewToggle.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b));
          refresh();
        });
        viewToggle.appendChild(b);
      });
      const search = el("input", { type: "search", class: "search-input", placeholder: "Search tasks" });
      search.addEventListener("input", ui.debounce(() => { state.search = search.value.trim(); state.page = 1; refresh(); }));
      const prioSel = ui.select([{ value: "", label: "All priorities" }, ...PRIORITIES], "");
      const deptSel = ui.select([{ value: "", label: "All departments" }, ...departments.map((d) => ({ value: d.id, label: d.name }))], "");
      const assigneeOptions = [{ value: "", label: "Anyone" }, { value: "me", label: "Assigned to me" }, { value: "unassigned", label: "Unassigned" }];
      if (ctx.can("tasks:read_all")) users.forEach((u) => assigneeOptions.push({ value: u.id, label: u.full_name }));
      const assigneeSel = ui.select(assigneeOptions, state.assignee);
      const statusSel = ui.select([{ value: "", label: "All statuses" }, ...STATUSES], "");
      const overdue = el("input", { type: "checkbox", checked: state.overdue });
      [[prioSel, "priority"], [deptSel, "department_id"], [assigneeSel, "assignee"], [statusSel, "status"]].forEach(([sel, key]) =>
        sel.addEventListener("change", () => { state[key] = sel.value; state.page = 1; refresh(); }));
      overdue.addEventListener("change", () => { state.overdue = overdue.checked; state.page = 1; refresh(); });

      const actions = [];
      if (ctx.can("tasks:read_all")) actions.push(ui.button("Find duplicates", { iconName: "copy", onClick: duplicatesDialog }));
      if (ctx.can("tasks:update_all")) {
        actions.push(ui.button("Recalculate priorities", { iconName: "flag", onClick: async () => {
          const res = await api.post("/tasks/recalculate-priorities"); ui.toast(res.summary, "success"); refresh();
        } }));
      }
      if (ctx.can("tasks:create")) actions.push(ui.button("New task", { variant: "primary", iconName: "plus", onClick: () => newTaskDialog(lookups, ctx, (id) => { refresh(); open(id); }) }));

      container.append(ui.pageHead("Task Management", "Priority scores combine base priority, deadlines, urgency and escalation (0–100)", actions),
        statsRow, el("div", { class: "toolbar" }, viewToggle, search, prioSel, deptSel, assigneeSel, statusSel, el("label", { class: "check" }, overdue, "Overdue only")), content);
      paintStats(stats);
      await refresh();
      const taskId = Number(params.get("task"));
      if (taskId) openTask(taskId, lookups, ctx, refresh);
    },
  };
})();
