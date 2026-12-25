/* Sign-in and registration page. */
(function () {
  "use strict";
  const { api, ui } = window.OpsPilot;
  const { el, icon, field, select } = ui;
  const root = document.getElementById("auth-root");
  let config = { allow_registration: false, departments: [], demo_accounts: [] };

  function setupTheme() {
    const btn = document.getElementById("theme-toggle");
    const paint = () => { ui.clear(btn); btn.appendChild(icon(document.documentElement.dataset.theme === "dark" ? "sun" : "moon")); };
    btn.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      localStorage.setItem("opspilot.theme", next);
      paint();
    });
    paint();
  }

  function errorBox() { return el("div", { class: "callout critical mb-16", hidden: true, role: "alert" }); }
  function showError(box, message) { ui.clear(box); box.append(icon("alert"), el("span", { text: message })); box.hidden = false; }

  function finish(data) {
    api.setSession(data.access_token, data.user);
    location.href = "app.html";
  }

  function loginView() {
    const email = el("input", { type: "email", name: "email", autocomplete: "username", required: true, placeholder: "you@company.com" });
    const password = el("input", { type: "password", name: "password", autocomplete: "current-password", required: true });
    const err = errorBox();
    const submit = el("button", { class: "btn primary block", type: "submit" }, "Sign in");
    const form = el("form", { class: "stack", novalidate: true }, err, field("Email", email), field("Password", password), submit);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.hidden = true;
      if (!email.value.trim() || !password.value) { showError(err, "Enter your email and password."); return; }
      await ui.busy(submit, async () => {
        try {
          finish(await api.publicPost("/auth/login", { email: email.value.trim(), password: password.value }));
        } catch (ex) {
          showError(err, ex.message);
        }
      });
    });
    const nodes = [el("h2", { text: "Welcome back" }), el("p", { class: "muted mb-16", text: "Sign in to your operations workspace." })];
    if (new URLSearchParams(location.search).get("expired")) {
      nodes.push(el("div", { class: "callout warn mb-16" }, icon("info"), el("span", { text: "Your session expired. Please sign in again." })));
    }
    nodes.push(form);
    if (config.demo_accounts.length) {
      nodes.push(el("div", { class: "demo-accounts" }, el("div", { class: "faint", text: "Demo workspace – choose an account, then enter the demo password from the README:" }),
        config.demo_accounts.map((a) => el("button", {
          type: "button", title: a.email,
          onClick: () => { email.value = a.email; password.focus(); },
        }, `${a.full_name} · ${a.role}`))));
    }
    if (config.allow_registration) {
      nodes.push(el("p", { class: "small muted mt-16" }, "New to AI Business Ops? ",
        el("a", { href: "#register", onClick: (e) => { e.preventDefault(); render("register"); } }, "Create an account")));
    }
    return nodes;
  }

  function registerView() {
    const name = el("input", { name: "full_name", autocomplete: "name", required: true });
    const email = el("input", { type: "email", name: "email", autocomplete: "email", required: true });
    const password = el("input", { type: "password", name: "password", autocomplete: "new-password", required: true });
    const confirm = el("input", { type: "password", autocomplete: "new-password", required: true });
    const jobTitle = el("input", { name: "job_title", placeholder: "Optional" });
    const dept = select([{ value: "", label: "Select department (optional)" },
      ...config.departments.map((d) => ({ value: d.id, label: d.name }))], "");
    const err = errorBox();
    const submit = el("button", { class: "btn primary block", type: "submit" }, "Create account");
    const form = el("form", { class: "stack", novalidate: true }, err, field("Full name", name), field("Work email", email),
      field("Password", password, "At least 8 characters with letters and numbers"), field("Confirm password", confirm),
      field("Department", dept), field("Job title", jobTitle), submit);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.hidden = true;
      if (password.value !== confirm.value) { showError(err, "Passwords do not match."); return; }
      await ui.busy(submit, async () => {
        try {
          finish(await api.publicPost("/auth/register", {
            full_name: name.value.trim(), email: email.value.trim(), password: password.value,
            department_id: dept.value ? Number(dept.value) : null, job_title: jobTitle.value.trim(),
          }));
        } catch (ex) {
          const fieldErrors = ex.data && ex.data.errors ? ex.data.errors.map((x) => `${ui.fmt.humanize(x.field)}: ${x.message}`).join(" · ") : null;
          showError(err, fieldErrors || ex.message);
        }
      });
    });
    return [el("h2", { text: "Create your account" }),
      el("p", { class: "muted mb-16", text: "New accounts start with the Employee role. An administrator can change roles later." }),
      form,
      el("p", { class: "small muted mt-16" }, "Already have an account? ",
        el("a", { href: "#login", onClick: (e) => { e.preventDefault(); render("login"); } }, "Sign in"))];
  }

  function render(view) {
    ui.clear(root);
    ui.append(root, [view === "register" && config.allow_registration ? registerView() : loginView()]);
    const first = root.querySelector("input");
    if (first) first.focus();
  }

  async function init() {
    setupTheme();
    if (api.getToken()) {
      try { await api.get("/auth/me"); location.href = "app.html"; return; } catch (e) { api.clearSession(); }
    }
    try {
      config = await api.publicGet("/auth/config");
    } catch (e) {
      ui.clear(root);
      root.append(el("div", { class: "callout critical" }, icon("alert"), el("span", { text: e.message })));
      return;
    }
    render(location.hash === "#register" ? "register" : "login");
  }

  init();
})();
