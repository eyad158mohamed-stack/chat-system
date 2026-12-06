/* Browser client for Student 3's account and group API routes. */
(function () {
  "use strict";

  const TOKEN_KEY = "chat-system-token";

  function getToken() {
    return window.localStorage.getItem(TOKEN_KEY);
  }

  function saveToken(token) {
    window.localStorage.setItem(TOKEN_KEY, token);
  }

  function clearToken() {
    window.localStorage.removeItem(TOKEN_KEY);
  }

  async function request(path, options) {
    const settings = options || {};
    const headers = new Headers(settings.headers || {});
    const token = getToken();

    if (settings.body !== undefined) {
      headers.set("Content-Type", "application/json");
    }
    if (settings.auth !== false && token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    const response = await fetch(path, {
      method: settings.method || "GET",
      headers,
      body: settings.body === undefined ? undefined : JSON.stringify(settings.body),
    });

    const contentType = response.headers.get("content-type") || "";
    const result = contentType.includes("application/json")
      ? await response.json()
      : await response.text();

    if (!response.ok) {
      let message = `Request failed (${response.status})`;
      if (result && typeof result === "object") {
        const detail = result.detail;
        message = Array.isArray(detail)
          ? detail.map((item) => item.msg || JSON.stringify(item)).join(", ")
          : detail || message;
      } else if (typeof result === "string" && result) {
        message = result;
      }
      const error = new Error(message);
      error.status = response.status;
      throw error;
    }

    return result;
  }

  async function register(user, password) {
    return request("/api/register", {
      method: "POST",
      auth: false,
      body: { user, pass: password },
    });
  }

  async function login(user, password) {
    const result = await request("/api/login", {
      method: "POST",
      auth: false,
      body: { user, pass: password },
    });
    if (!result || typeof result.token !== "string" || !result.token) {
      throw new Error("The server did not return a login token.");
    }
    saveToken(result.token);
    return result;
  }

  async function listUsers() {
    return request("/api/users");
  }

  async function listGroups() {
    return request("/api/groups");
  }

  async function createGroup(name, members) {
    return request("/api/groups", {
      method: "POST",
      body: { name, members },
    });
  }

  window.ChatAccount = Object.freeze({
    register,
    login,
    logout: clearToken,
    getToken,
    listUsers,
    listGroups,
    createGroup,
  });
})();
