/* Email Intelligence: triaged inbox, AI analysis, task conversion and approval-gated replies/meetings. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const CATEGORIES = ["request", "support", "finance", "meeting", "sales", "hr", "legal", "information", "marketing", "spam", "other"];
  const STATUSES = ["new", "processed", "replied", "failed", "archived"];
  const SENTIMENT = { positive: "good", neutral: "", negative: "critical", frustrated: "critical" };

  function importDialog(onDone) {
    const sender = el("input", { type: "email", placeholder: "client@company.com" });
    const name = el("input", { placeholder: "Optional" });
    const subject = el("input");
    const body = el("textarea", { rows: 8, placeholder: "Paste the email body…" });
    const processNow = el("input", { type: "checkbox", checked: true });
    ui.modal({
      title: "Import an email", size: "lg",
      body: el("div", { class: "form-grid" }, ui.field("Sender email", sender), ui.field("Sender name", name),
        ui.field("Subject", subject, null, "full"), ui.field("Body", body, null, "full"),
        el("label", { class: "check full" }, processNow, "Analyse now (runs the Email to Task workflow)")),
      actions: [{ label: "Cancel", variant: "ghost" }, {
        label: "Import", variant: "primary", icon: "upload",
        onClick: async () => {
          const res = await api.post("/emails", { sender_email: sender.value.trim(), sender_name: name.value.trim(),
            subject: subject.value.trim(), body: body.value, process_now: processNow.checked });
          ui.toast(res.workflow_run_ids.length ? "Email imported and analysed by the Email to Task workflow" : "Email imported", "success");
          onDone(res.email.id);
        },
      }],
    });
  }

  function meetingDialog(email, onDone) {
    const start = new Date(Date.now() + 86400000);
    start.setMinutes(0, 0, 0);
    const title = el("input", { value: `Meeting: ${email.subject}`.slice(0, 200) });
    const when = el("input", { type: "datetime-local", value: fmt.toLocalInput(start.toISOString()) });
    const duration = ui.select([15, 30, 45, 60, 90].map((m) => ({ value: m, label: `${m} minutes` })), 30);
    const attendees = el("input", { value: email.sender_email, placeholder: "Comma-separated emails" });
    ui.modal({
      title: "Schedule a meeting",
      subtitle: "Creating a calendar event modifies an external system, so it is sent for approval first.",
      body: el("div", { class: "form-grid" }, ui.field("Title", title, null, "full"), ui.field("Start", when), ui.field("Duration", duration),
        ui.field("Attendees", attendees, "Separate addresses with commas", "full")),
      actions: [{ label: "Cancel", variant: "ghost" }, {
        label: "Request approval", variant: "primary", icon: "shield",
        onClick: async () => {
          const res = await api.post(`/emails/${email.id}/schedule-meeting`, {
            title: title.value.trim(), start: fmt.fromLocalInput(when.value), duration_minutes: Number(duration.value),
            attendees: attendees.value.split(",").map((a) => a.trim()).filter(Boolean),
          });
          ui.toast(res.message, "success");
          onDone();
        },
      }],
    });
  }

  function itemList(items, renderItem, emptyText) {
    if (!items || !items.length) return el("p", { class: "faint small", text: emptyText });
    return el("ul", { class: "bullets" }, items.map(renderItem));
  }

  function detailView(email, ctx, refresh) {
    const canProcess = ctx.can("emails:process");
    const canReply = ctx.can("emails:reply");
    const actions = el("div", { class: "row" });
    if (canProcess) {
      actions.append(
        ui.button("Re-analyse", { size: "sm", iconName: "sparkles", onClick: async () => {
          const res = await api.post(`/emails/${email.id}/analyze`); ui.toast(res.message, "success"); refresh(email.id);
        } }),
        ui.button("Create tasks", { size: "sm", iconName: "tasks", onClick: async () => {
          const res = await api.post(`/emails/${email.id}/create-tasks`);
          ui.toast(res.message + (res.duplicates_skipped ? ` (${res.duplicates_skipped} duplicate(s) skipped)` : ""), res.tasks_created ? "success" : "info");
          refresh(email.id);
        } }),
        ui.button(email.status === "archived" ? "Restore" : "Archive", { size: "sm", iconName: "archive", onClick: async () => {
          await api.post(`/emails/${email.id}/archive`); refresh(email.status === "archived" ? email.id : null);
        } }),
        ui.button("Delete", { size: "sm", variant: "danger", iconName: "trash", onClick: async () => {
          if (!(await ui.confirm({ title: "Delete email?", message: `“${email.subject}” will be removed permanently.`, confirmLabel: "Delete", danger: true }))) return;
          await api.del(`/emails/${email.id}`); ui.toast("Email deleted", "success"); refresh(null);
        } }));
    }

    const urgency = el("div", null,
      el("div", { class: "row between small" }, el("span", { class: "strong", text: "Urgency" }), el("span", { class: "num", text: `${email.urgency_score}/100` })),
      el("div", { class: `meter ${email.urgency_score >= 70 ? "critical" : email.urgency_score >= 40 ? "warn" : ""} mt-8` }, el("span", { style: { width: `${email.urgency_score}%` } })),
      email.urgency_reason ? el("p", { class: "small muted mt-8", text: email.urgency_reason }) : null);

    const reply = el("div");
    if (canReply && email.status !== "archived") {
      const draft = el("textarea", { rows: 7, value: email.reply_draft || "" });
      const pending = (email.approvals || []).find((a) => a.action_type === "send_email_reply" && a.status === "pending");
      reply.append(el("div", { class: "section-title", text: "AI reply draft" }),
        !email.mail_connected ? el("div", { class: "callout warn mb-8 small" }, icon("alert"),
          el("span", { text: "No mail integration is connected. Connect Gmail or Outlook in Settings → Integrations to send replies." })) : null,
        draft,
        el("div", { class: "row between mt-8" },
          el("span", { class: "faint small" }, icon("lock"), " Sending requires human approval"),
          el("div", { class: "row" },
            ui.button("Save draft", { size: "sm", onClick: async () => {
              await api.put(`/emails/${email.id}/reply-draft`, { body: draft.value }); ui.toast("Draft saved", "success");
            } }),
            ui.button("Schedule meeting", { size: "sm", iconName: "calendar", disabled: !email.calendar_connected,
              title: email.calendar_connected ? "" : "Connect Google Calendar first", onClick: () => meetingDialog(email, () => refresh(email.id)) }),
            ui.button(pending ? "Awaiting approval" : "Request send", { size: "sm", variant: "primary", iconName: "send", disabled: Boolean(pending) || !email.mail_connected,
              onClick: async () => {
                const res = await api.post(`/emails/${email.id}/send-reply`, { body: draft.value });
                ui.toast(res.message, "success", 6000);
                ctx.refreshCounts();
                refresh(email.id);
              } }))));
    }

    return el("div", { class: "card-body" },
      el("div", { class: "row between", style: { alignItems: "flex-start" } },
        el("div", { style: { minWidth: 0 } }, el("h2", { class: "wrap-anywhere", text: email.subject }),
          el("div", { class: "muted small mt-8" }, `${email.sender_name || ""} <${email.sender_email}> · ${fmt.dateTime(email.received_at)} · via ${fmt.humanize(email.provider)}`)),
        actions),
      el("div", { class: "row mt-12" }, ui.statusBadge("email", email.status), email.category ? ui.badge(email.category, "accent") : null,
        email.is_urgent ? ui.badge("Urgent", "critical", true) : null, email.sentiment ? ui.badge(email.sentiment, SENTIMENT[email.sentiment] || "") : null,
        email.requires_action ? ui.badge("Action required", "warn") : null, email.department ? el("span", { class: "chip" }, icon("building"), email.department) : null),
      email.error ? el("div", { class: "callout critical mt-12 small" }, icon("alert"), el("span", { text: email.error })) : null,
      el("div", { class: "grid grid-2 mt-16" },
        el("div", { class: "card card-pad" }, el("div", { class: "section-title", style: { marginTop: 0 }, text: "AI summary" }),
          el("p", { class: "small", text: email.summary || "Not analysed yet." }),
          email.ai_provider ? el("p", { class: "faint small mt-8", text: `Analysed by ${email.ai_provider} · ${fmt.relative(email.processed_at)}` }) : null),
        el("div", { class: "card card-pad" }, urgency)),
      el("div", { class: "grid grid-2" },
        el("div", null, el("div", { class: "section-title", text: "Action items" }),
          itemList(email.action_items, (a) => el("li", null, el("span", { class: "strong", text: a.title }),
            el("span", { class: "faint small", text: ` · ${fmt.humanize(a.priority)}${a.due_date ? " · due " + fmt.date(a.due_date) : ""}` })), "No action items detected.")),
        el("div", null, el("div", { class: "section-title", text: "Deadlines" }),
          itemList(email.deadlines, (d) => el("li", null, el("span", { text: d.description }),
            d.due_date ? el("span", { class: "faint small", text: ` · ${fmt.date(d.due_date)}` }) : null), "No deadlines detected."))),
      el("div", { class: "section-title", text: "Original message" }),
      el("div", { class: "card card-pad small pre-line wrap-anywhere", text: email.body }),
      reply,
      email.tasks && email.tasks.length ? el("div", null, el("div", { class: "section-title", text: `Tasks created (${email.tasks.length})` }),
        el("ul", { class: "bullets" }, email.tasks.map((t) => el("li", null, el("a", { href: `#/tasks?task=${t.id}`, text: t.title }), " ",
          ui.statusBadge("task", t.status))))) : null,
      email.approvals && email.approvals.length ? el("div", null, el("div", { class: "section-title", text: "Approval requests" }),
        el("ul", { class: "bullets" }, email.approvals.map((a) => el("li", null, el("a", { href: `#/approvals?approval=${a.id}`, text: a.title }), " ",
          ui.statusBadge("approval", a.status))))) : null);
  }

  window.OpsPilot.pages.emails = {
    async render(container, params, ctx) {
      const state = { page: 1, status: params.get("status") || "", category: "", urgent: "", search: "", selected: Number(params.get("email")) || null };
      const stats = await api.get("/emails/stats");
      const statsRow = el("div", { class: "kpi-grid" });
      const listPane = el("div", { class: "card list-pane" });
      const detailPane = el("div", { class: "card detail-pane" });

      function paintStats(s) {
        ui.clear(statsRow).append(
          ui.kpi({ label: "Inbox", value: s.total, iconName: "inbox" }),
          ui.kpi({ label: "Awaiting triage", value: s.new }),
          ui.kpi({ label: "Urgent", value: s.urgent, subClass: s.urgent ? "bad" : "", sub: s.urgent ? "Flagged by the Email Agent" : "None" }),
          ui.kpi({ label: "Need action", value: s.requires_action }),
          ui.kpi({ label: "Replied", value: s.replied }),
          ui.kpi({ label: "Tasks created", value: s.tasks_created, iconName: "tasks" }));
      }

      async function loadList() {
        listPane.classList.add("page-loading");
        try {
          const data = await api.get("/emails", { page: state.page, page_size: 20, status: state.status, category: state.category,
            urgent: state.urgent === "" ? undefined : state.urgent, search: state.search });
          ui.clear(listPane);
          if (!data.items.length) listPane.appendChild(ui.empty("No emails match", "Try different filters or sync the inbox.", "mail"));
          data.items.forEach((e) => {
            const item = el("div", { class: `list-item ${e.id === state.selected ? "active" : ""} ${e.status === "new" ? "unread" : ""}`, tabindex: 0 },
              el("div", { class: "row between nowrap" }, el("span", { class: "li-title truncate", text: e.sender_name || e.sender_email }),
                el("span", { class: "li-meta", text: fmt.relative(e.received_at) })),
              el("div", { class: "small truncate", text: e.subject }),
              el("div", { class: "row mt-8" }, e.is_urgent ? ui.badge("Urgent", "critical") : null, e.category ? ui.badge(e.category, "") : null,
                e.status === "new" ? ui.badge("New", "accent") : null, e.status === "replied" ? ui.badge("Replied", "good") : null));
            const open = () => { state.selected = e.id; ctx.setParams({ email: e.id }); listPane.querySelectorAll(".list-item").forEach((n) => n.classList.remove("active")); item.classList.add("active"); loadDetail(e.id); };
            item.addEventListener("click", open);
            item.addEventListener("keydown", (ev) => { if (ev.key === "Enter") open(); });
            listPane.appendChild(item);
          });
          if (data.total > data.page_size) {
            listPane.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; loadList(); } }));
          }
        } catch (e) { ui.handleError(e); } finally { listPane.classList.remove("page-loading"); }
      }

      async function loadDetail(id) {
        if (!id) { ui.clear(detailPane).appendChild(ui.empty("Select an email", "AI analysis, action items and reply drafts appear here.", "mail")); return; }
        detailPane.classList.add("page-loading");
        try {
          const email = await api.get(`/emails/${id}`);
          ui.clear(detailPane).appendChild(detailView(email, ctx, refresh));
        } catch (e) {
          ui.clear(detailPane).appendChild(ui.empty("Email unavailable", e.message, "alert"));
        } finally { detailPane.classList.remove("page-loading"); }
      }

      async function refresh(selectId) {
        state.selected = selectId === undefined ? state.selected : selectId;
        ctx.setParams(state.selected ? { email: state.selected } : {});
        const [s] = await Promise.all([api.get("/emails/stats"), loadList()]);
        paintStats(s);
        await loadDetail(state.selected);
      }

      const search = el("input", { type: "search", class: "search-input", placeholder: "Search subject, sender or content" });
      search.addEventListener("input", ui.debounce(() => { state.search = search.value.trim(); state.page = 1; loadList(); }));
      const statusSel = ui.select([{ value: "", label: "Active inbox" }, ...STATUSES], state.status);
      const catSel = ui.select([{ value: "", label: "All categories" }, ...CATEGORIES], "");
      const urgentSel = ui.select([{ value: "", label: "Any urgency" }, { value: "true", label: "Urgent only" }, { value: "false", label: "Not urgent" }], "");
      [[statusSel, "status"], [catSel, "category"], [urgentSel, "urgent"]].forEach(([sel, key]) =>
        sel.addEventListener("change", () => { state[key] = sel.value; state.page = 1; loadList(); }));

      const actions = [];
      if (ctx.can("emails:process")) {
        actions.push(
          ui.button("Sync inbox", { iconName: "refresh", onClick: async () => {
            const res = await api.post("/emails/sync");
            ui.toast(res.message, res.errors.length ? "warning" : "success");
            await refresh();
          } }),
          ui.button("Process new", { iconName: "sparkles", onClick: async () => {
            const res = await api.post("/emails/process", { create_tasks: true });
            ui.toast(res.message, "success", 6000);
            await refresh();
          } }),
          ui.button("Import email", { variant: "primary", iconName: "plus", onClick: () => importDialog((id) => refresh(id)) }));
      }
      if (!stats.connected_providers.length && ctx.can("emails:process")) {
        container.appendChild(el("div", { class: "callout warn mb-16" }, icon("plug"),
          el("span", null, "No mailbox is connected. ", ctx.can("integrations:manage") ? el("a", { href: "#/settings?tab=integrations", text: "Connect Gmail or Outlook" }) : "Ask an administrator to connect Gmail or Outlook",
            " to sync email automatically. You can still import emails manually.")));
      }
      container.prepend(ui.pageHead("Email Intelligence", `Connected mailboxes: ${stats.connected_providers.map(fmt.humanize).join(", ") || "none"}`, actions));
      container.append(statsRow, el("div", { class: "toolbar" }, search, statusSel, catSel, urgentSel), el("div", { class: "split" }, listPane, detailPane));
      paintStats(stats);
      await Promise.all([loadList(), loadDetail(state.selected)]);
    },
  };
})();
