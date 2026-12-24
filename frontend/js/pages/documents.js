/* Document Intelligence: validated uploads, Drive import, AI extraction and request-to-task conversion. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, fmt } = ui;
  window.OpsPilot.pages = window.OpsPilot.pages || {};

  const DOC_TYPES = ["invoice", "contract", "report", "proposal", "policy", "request", "meeting_notes", "spreadsheet", "other"];
  const FILE_ICONS = { pdf: "file", docx: "file", xlsx: "columns", csv: "columns", txt: "file" };

  function uploader(stats, departments, ctx, onUploaded) {
    const input = el("input", { type: "file", multiple: true, accept: stats.allowed_extensions.join(","), hidden: true });
    const dept = ui.select([{ value: "", label: "Department: auto-detect" }, ...departments.map((d) => ({ value: d.id, label: d.name }))], "");
    const processNow = el("input", { type: "checkbox", checked: true });
    const status = el("div", { class: "small mt-8" });
    const zone = el("div", { class: "dropzone", tabindex: 0, role: "button", "aria-label": "Upload documents" },
      icon("upload"), el("div", { class: "strong", text: "Drop files here or click to browse" }),
      el("div", { class: "small faint mt-8", text: `${stats.allowed_extensions.map((e) => e.slice(1).toUpperCase()).join(", ")} · up to ${stats.max_upload_mb} MB each · max 10 files` }));

    async function upload(files) {
      if (!files.length) return;
      const form = new FormData();
      Array.from(files).forEach((f) => form.append("files", f));
      if (dept.value) form.append("department_id", dept.value);
      form.append("process_now", processNow.checked ? "true" : "false");
      ui.clear(status).append(el("span", { class: "spinner" }), ` Uploading ${files.length} file(s)…`);
      zone.classList.add("page-loading");
      try {
        const res = await api.upload("/documents/upload", form);
        ui.clear(status);
        ui.toast(res.message, res.errors.length ? "warning" : "success", 6000);
        res.errors.forEach((e) => status.appendChild(el("div", { class: "callout critical small mb-8" }, icon("alert"), el("span", { text: `${e.filename}: ${e.error}` }))));
        onUploaded(res.documents.length === 1 ? res.documents[0].id : null, processNow.checked && res.workflow_run_ids.length > 0);
      } catch (e) {
        ui.clear(status);
        const errors = e.data && e.data.detail && e.data.detail.errors;
        if (errors) errors.forEach((x) => status.appendChild(el("div", { class: "callout critical small mb-8" }, icon("alert"), el("span", { text: `${x.filename}: ${x.error}` }))));
        else ui.handleError(e);
      } finally {
        zone.classList.remove("page-loading");
        input.value = "";
      }
    }
    zone.addEventListener("click", () => input.click());
    zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); upload(e.dataTransfer.files); });
    input.addEventListener("change", () => upload(input.files));

    return el("div", { class: "card" },
      el("div", { class: "card-head" }, el("div", null, el("h3", { text: "Upload documents" }),
        el("p", { text: "Files are validated by type, size and signature before the Document Agent extracts text, deadlines and requests." }))),
      el("div", { class: "card-body" }, zone, input,
        el("div", { class: "row mt-12" }, el("div", { style: { minWidth: "220px" } }, dept), el("label", { class: "check" }, processNow, "Analyse immediately")),
        status));
  }

  function openDetail(id, ctx, onChange, analysing) {
    let closed = false, polls = 0, timer = null, notify = false;
    const d = ui.drawer({ title: "Loading…", body: ui.loading(), onClose: () => { closed = true; clearTimeout(timer); } });
    async function load() {
      try {
        const doc = await api.get(`/documents/${id}`);
        d.setTitle(doc.original_name, `${doc.file_type.toUpperCase()} · ${fmt.bytes(doc.size_bytes)} · uploaded ${fmt.relative(doc.created_at)}${doc.uploaded_by ? " by " + doc.uploaded_by.full_name : ""}`);
        const checks = [];
        const actionList = doc.action_items.length
          ? el("div", { class: "stack" }, doc.action_items.map((a, i) => {
            const cb = el("input", { type: "checkbox", checked: true, value: String(i) });
            checks.push(cb);
            return el("label", { class: "check", style: { alignItems: "flex-start" } }, cb,
              el("span", null, el("span", { class: "strong small", text: a.title }),
                el("span", { class: "faint small", text: ` · ${fmt.humanize(a.priority)}${a.due_date ? " · due " + fmt.date(a.due_date) : ""}` }),
                a.description ? el("div", { class: "small muted", text: a.description }) : null));
          }))
          : el("p", { class: "faint small", text: "No actionable requests were found." });
        const entities = doc.entities || {};
        const entityBlock = ["people", "organizations", "amounts", "dates", "emails"].filter((k) => (entities[k] || []).length)
          .map((k) => el("div", { class: "mb-8" }, el("div", { class: "small faint mb-8", text: fmt.humanize(k) }),
            el("div", { class: "chips" }, entities[k].map((v) => el("span", { class: "chip", text: v })))));
        const textBox = el("pre", { hidden: true, text: doc.extracted_text || "No text extracted." });
        const toggleText = el("button", { class: "btn ghost sm", type: "button" }, icon("eye"), "Show extracted text");
        toggleText.addEventListener("click", () => { textBox.hidden = !textBox.hidden; toggleText.lastChild.textContent = textBox.hidden ? "Show extracted text" : "Hide extracted text"; });

        d.setBody(el("div", null,
          el("div", { class: "row" }, ui.statusBadge("document", doc.status), doc.doc_type ? ui.badge(doc.doc_type, "accent") : null,
            doc.department ? el("span", { class: "chip" }, icon("building"), doc.department) : null,
            el("span", { class: "faint small", text: `${doc.page_count ? doc.page_count + " page(s) · " : ""}${fmt.number(doc.word_count)} words` })),
          doc.error ? el("div", { class: "callout critical mt-12 small" }, icon("alert"), el("span", { text: doc.error })) : null,
          el("div", { class: "section-title", text: "AI summary" }), el("p", { class: "small", text: doc.summary || "Not analysed yet." }),
          doc.ai_provider ? el("p", { class: "faint small mt-8", text: `Analysed by ${doc.ai_provider} · ${fmt.relative(doc.processed_at)}` }) : null,
          doc.key_points.length ? el("div", null, el("div", { class: "section-title", text: "Key points" }), el("ul", { class: "bullets small" }, doc.key_points.map((k) => el("li", { text: k })))) : null,
          el("div", { class: "section-title", text: "Deadlines" }),
          doc.deadlines.length ? el("ul", { class: "bullets small" }, doc.deadlines.map((x) => el("li", null, x.description, x.due_date ? el("span", { class: "faint", text: ` · ${fmt.date(x.due_date)}` }) : null)))
            : el("p", { class: "faint small", text: "No deadlines found." }),
          el("div", { class: "section-title", text: `Requests & action items (${doc.action_items.length})` }), actionList,
          entityBlock.length ? el("div", null, el("div", { class: "section-title", text: "Extracted entities" }), entityBlock) : null,
          doc.tasks.length ? el("div", null, el("div", { class: "section-title", text: `Tasks created (${doc.tasks.length})` }),
            el("ul", { class: "bullets small" }, doc.tasks.map((t) => el("li", null, el("a", { href: `#/tasks?task=${t.id}`, text: t.title }), " ", ui.statusBadge("task", t.status))))) : null,
          el("div", { class: "section-title", text: "Content" }), toggleText, textBox));

        const footer = [ui.button("Download", { size: "sm", iconName: "download", onClick: () => api.download(`/documents/${doc.id}/download`, null, doc.original_name) })];
        if (ctx.can("documents:process")) {
          footer.push(ui.button("Re-analyse", { size: "sm", iconName: "sparkles", onClick: async () => {
            const res = await api.post(`/documents/${doc.id}/process`); ui.toast(res.message, "success"); await load(); onChange();
          } }));
        }
        if (ctx.can("documents:process") && ctx.can("tasks:create") && doc.action_items.length) {
          footer.push(ui.button("Create selected tasks", { size: "sm", variant: "primary", iconName: "tasks", onClick: async () => {
            const indexes = checks.filter((c) => c.checked).map((c) => Number(c.value));
            if (!indexes.length) { ui.toast("Select at least one request", "warning"); return; }
            const res = await api.post(`/documents/${doc.id}/create-tasks`, { action_indexes: indexes });
            ui.toast(res.message + (res.duplicates_skipped ? ` (${res.duplicates_skipped} duplicate(s) skipped)` : ""), res.tasks_created ? "success" : "info");
            await load(); onChange();
          } }));
        }
        if (ctx.can("documents:delete")) {
          footer.push(ui.button("Delete", { size: "sm", variant: "danger", iconName: "trash", onClick: async () => {
            if (!(await ui.confirm({ title: "Delete document?", message: `“${doc.original_name}” and its stored file will be removed.`, confirmLabel: "Delete", danger: true }))) return;
            await api.del(`/documents/${doc.id}`); ui.toast("Document deleted", "success"); d.close(); onChange();
          } }));
        }
        d.setFooter(footer);
        // Right after an upload the Document to Task workflow runs in the background: keep the drawer live until the
        // analysis and its tasks are in (about 30 s at most), then refresh the list and stats once.
        const working = doc.status === "processing" || (analysing && (doc.status === "uploaded"
          || (doc.status === "processed" && doc.action_items.length > 0 && !doc.tasks.length)));
        if (working && !closed && polls < 20) { polls += 1; notify = true; timer = setTimeout(() => { if (!closed) load(); }, 1500); }
        else if (notify || (analysing && polls === 0)) { notify = false; analysing = false; onChange(); }
      } catch (e) {
        d.setTitle("Document unavailable");
        d.setBody(ui.empty("Could not load the document", e.message, "alert"));
      }
    }
    load();
  }

  window.OpsPilot.pages.documents = {
    async render(container, params, ctx) {
      const state = { page: 1, status: "", file_type: "", doc_type: "", search: "" };
      const [stats, departments] = await Promise.all([api.get("/documents/stats"), api.get("/departments")]);
      const statsRow = el("div", { class: "kpi-grid" });
      const tableCard = el("div", { class: "card" });

      function paintStats(s) {
        ui.clear(statsRow).append(
          ui.kpi({ label: "Documents", value: s.total, iconName: "file" }),
          ui.kpi({ label: "Analysed", value: s.processed }),
          ui.kpi({ label: "Awaiting analysis", value: s.pending }),
          ui.kpi({ label: "Deadlines found", value: s.deadlines_found, iconName: "calendar" }),
          ui.kpi({ label: "Requests extracted", value: s.action_items }),
          ui.kpi({ label: "Tasks created", value: s.tasks_created, iconName: "tasks" }));
      }

      async function load() {
        tableCard.classList.add("page-loading");
        try {
          const data = await api.get("/documents", { page: state.page, page_size: 15, status: state.status, file_type: state.file_type,
            doc_type: state.doc_type, search: state.search });
          ui.clear(tableCard).append(ui.table({
            columns: [
              { key: "name", label: "Document", render: (d) => el("div", { class: "row nowrap" }, icon(FILE_ICONS[d.file_type] || "file"),
                el("div", { style: { minWidth: 0 } }, el("div", { class: "strong truncate", style: { maxWidth: "320px" }, text: d.original_name }),
                  el("div", { class: "faint small", text: `${d.file_type.toUpperCase()} · ${fmt.bytes(d.size_bytes)} · ${fmt.humanize(d.source)}` }))) },
              { key: "type", label: "Type", render: (d) => d.doc_type ? ui.badge(d.doc_type, "") : "—" },
              { key: "status", label: "Status", render: (d) => ui.statusBadge("document", d.status) },
              { key: "deadlines", label: "Deadlines", num: true, render: (d) => String(d.deadlines.length) },
              { key: "requests", label: "Requests", num: true, render: (d) => String(d.action_items.length) },
              { key: "tasks", label: "Tasks", num: true, render: (d) => String(d.tasks_created) },
              { key: "dept", label: "Department", render: (d) => d.department || "—" },
              { key: "created", label: "Uploaded", render: (d) => fmt.relative(d.created_at) },
            ],
            rows: data.items, onRowClick: (d) => openDetail(d.id, ctx, refresh),
            emptyTitle: "No documents yet", emptyText: "Upload a PDF, DOCX, XLSX, CSV or TXT file to get started.",
          }));
          if (data.total > data.page_size) tableCard.appendChild(ui.pagination({ page: data.page, pageSize: data.page_size, total: data.total, onChange: (p) => { state.page = p; load(); } }));
        } catch (e) { ui.handleError(e); } finally { tableCard.classList.remove("page-loading"); }
      }

      async function refresh(openId, analysing) {
        const [s] = await Promise.all([api.get("/documents/stats"), load()]);
        paintStats(s);
        if (openId) openDetail(openId, ctx, refresh, analysing);
        else if (analysing) setTimeout(() => refresh(), 3000); // several files: show their analysis once it is done
      }

      const search = el("input", { type: "search", class: "search-input", placeholder: "Search file names or summaries" });
      search.addEventListener("input", ui.debounce(() => { state.search = search.value.trim(); state.page = 1; load(); }));
      const statusSel = ui.select([{ value: "", label: "All statuses" }, "uploaded", "processed", "failed"], "");
      const fileSel = ui.select([{ value: "", label: "All file types" }, ...["pdf", "docx", "xlsx", "csv", "txt"].map((t) => ({ value: t, label: t.toUpperCase() }))], "");
      const typeSel = ui.select([{ value: "", label: "All document types" }, ...DOC_TYPES], "");
      [[statusSel, "status"], [fileSel, "file_type"], [typeSel, "doc_type"]].forEach(([sel, key]) =>
        sel.addEventListener("change", () => { state[key] = sel.value; state.page = 1; load(); }));

      const actions = [];
      if (ctx.can("documents:upload") && ctx.can("documents:process")) {
        actions.push(ui.button("Import from Google Drive", { iconName: "download", disabled: !stats.drive_connected,
          title: stats.drive_connected ? "Import new files from the connected Drive folder (read-only)" : "Google Drive is not connected",
          onClick: async () => { const res = await api.post("/documents/import-drive"); ui.toast(res.message, "success"); await refresh(); } }));
      }
      container.append(ui.pageHead("Document Intelligence", "Extract information, deadlines and requests from business documents", actions), statsRow);
      if (ctx.can("documents:upload")) container.appendChild(el("div", { class: "mb-16" }, uploader(stats, departments, ctx, (id, analysing) => refresh(id, analysing))));
      container.append(el("div", { class: "toolbar" }, search, statusSel, fileSel, typeSel), tableCard);
      paintStats(stats);
      await load();
      const openId = Number(params.get("document"));
      if (openId) openDetail(openId, ctx, refresh);
    },
  };
})();
