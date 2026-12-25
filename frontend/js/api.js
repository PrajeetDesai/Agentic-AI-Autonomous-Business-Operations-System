/* AI Business Ops API client: JWT handling, JSON/multipart requests, error normalisation and downloads. */
(function () {
  "use strict";

  const TOKEN_KEY = "opspilot.token";
  const USER_KEY = "opspilot.user";
  // Same-origin by default (FastAPI serves the frontend). When the page is opened from the file system or a
  // static dev server such as VS Code Live Server (port 5500), call the default local API address instead.
  // The UI is served by the API itself (same origin) or by a separate static server (port 5173 by default),
  // in which case requests go to the API on port 8070 of the same host. Override with window.OPSPILOT_API_ORIGIN.
  const DEV_PORTS = ["5173", "5500", "5501"];
  const API_ORIGIN = window.OPSPILOT_API_ORIGIN ||
    (location.protocol === "file:" ? "http://localhost:8070"
      : DEV_PORTS.includes(location.port) ? `${location.protocol}//${location.hostname}:8070` : "");
  const BASE = API_ORIGIN + "/api";

  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.data = data;
    }
  }

  function getToken() { return localStorage.getItem(TOKEN_KEY); }
  function setSession(token, user) {
    localStorage.setItem(TOKEN_KEY, token);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  }
  function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }
  function cachedUser() {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); } catch (e) { return null; }
  }

  function buildUrl(path, query) {
    const url = new URL(BASE + path, location.origin);
    if (query) {
      Object.entries(query).forEach(([key, value]) => {
        if (value === undefined || value === null || value === "") return;
        url.searchParams.set(key, String(value));
      });
    }
    return API_ORIGIN ? url.toString() : url.pathname + url.search;
  }

  function messageFrom(data, status) {
    if (!data) return status >= 500 ? "Server error. Please try again." : `Request failed (${status})`;
    const detail = data.detail;
    if (typeof detail === "string") return detail;
    if (detail && typeof detail === "object") {
      if (detail.message) return detail.message;
      if (Array.isArray(detail)) return detail.map((d) => d.msg || String(d)).join("; ");
    }
    return `Request failed (${status})`;
  }

  async function request(method, path, options = {}) {
    const { body, query, form, raw, auth = true } = options;
    const headers = {};
    const token = getToken();
    if (auth && token) headers.Authorization = `Bearer ${token}`;
    let payload;
    if (form) {
      payload = form;
    } else if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    let response;
    try {
      response = await fetch(buildUrl(path, query), { method, headers, body: payload });
    } catch (err) {
      throw new ApiError("Cannot reach the AI Business Ops server. Check that the backend is running.", 0, null);
    }
    if (response.status === 401 && auth && !path.startsWith("/auth/login")) {
      clearSession();
      if (!location.pathname.endsWith("index.html") && location.pathname !== "/") {
        location.href = "index.html?expired=1";
      }
      throw new ApiError("Your session has expired. Please sign in again.", 401, null);
    }
    if (raw) {
      if (!response.ok) {
        let data = null;
        try { data = await response.json(); } catch (e) { /* not JSON */ }
        throw new ApiError(messageFrom(data, response.status), response.status, data);
      }
      return response;
    }
    let data = null;
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) {
      data = await response.json();
    } else if (response.status !== 204) {
      data = await response.text();
    }
    if (!response.ok) throw new ApiError(messageFrom(data, response.status), response.status, data);
    return data;
  }

  function filenameFrom(response, fallback) {
    const disposition = response.headers.get("content-disposition") || "";
    const match = /filename="?([^";]+)"?/i.exec(disposition);
    return match ? match[1] : fallback;
  }

  async function download(path, query, fallbackName = "download") {
    const response = await request("GET", path, { query, raw: true });
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filenameFrom(response, fallbackName);
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  window.OpsPilot = window.OpsPilot || {};
  window.OpsPilot.api = {
    ApiError,
    getToken,
    setSession,
    clearSession,
    cachedUser,
    get: (path, query) => request("GET", path, { query }),
    post: (path, body, query) => request("POST", path, { body: body === undefined ? {} : body, query }),
    put: (path, body) => request("PUT", path, { body }),
    patch: (path, body) => request("PATCH", path, { body }),
    del: (path) => request("DELETE", path),
    upload: (path, formData) => request("POST", path, { form: formData }),
    publicGet: (path) => request("GET", path, { auth: false }),
    publicPost: (path, body) => request("POST", path, { body, auth: false }),
    download,
  };
})();
