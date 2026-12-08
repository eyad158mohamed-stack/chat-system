(function (global) {
  "use strict";

  const OUTBOX = "chat.reliability.outbox.";
  const SEEN = "chat.reliability.seen.";
  const LAST_SEQ = "chat.reliability.lastSeq.";
  const BACKOFF = [500, 1000, 2000, 3000];
  const MAX_SEEN = 2000;

  let transport;
  let onIncoming;
  let user = "default";
  let token = null;
  let outbox = [];
  let seen = [];
  let seenSet = new Set();
  let sequence = 0;
  let retryIndex = 0;
  let retryTimer = null;
  let watchdogTimer = null;
  let lastActivity = Date.now();
  let connecting = false;
  let resending = false;
  let listenersInstalled = false;

  function key(prefix) {
    return prefix + encodeURIComponent(user);
  }

  function getJson(name, fallback) {
    try {
      const value = global.localStorage.getItem(name);
      return value === null ? fallback : JSON.parse(value);
    } catch {
      return fallback;
    }
  }

  function putJson(name, value) {
    try {
      global.localStorage.setItem(name, JSON.stringify(value));
    } catch {
      return false;
    }
    return true;
  }

  function loadState() {
    outbox = getJson(key(OUTBOX), []);
    seen = getJson(key(SEEN), []);
    if (!Array.isArray(outbox)) outbox = [];
    if (!Array.isArray(seen)) seen = [];
    seen = seen.slice(-MAX_SEEN);
    seenSet = new Set(seen);
    try {
      const stored = Number(global.localStorage.getItem(key(LAST_SEQ)));
      sequence = Number.isFinite(stored) && stored >= 0 ? stored : 0;
    } catch {
      sequence = 0;
    }
  }

  function saveOutbox() {
    putJson(key(OUTBOX), outbox);
  }

  function makeId() {
    if (global.crypto && typeof global.crypto.randomUUID === "function") {
      return global.crypto.randomUUID();
    }
    if (!global.crypto || typeof global.crypto.getRandomValues !== "function") {
      throw new Error("Secure random values are not available");
    }
    const bytes = new Uint8Array(16);
    global.crypto.getRandomValues(bytes);
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, value => value.toString(16).padStart(2, "0"));
    return hex.slice(0, 4).join("") + "-" + hex.slice(4, 6).join("") + "-"
      + hex.slice(6, 8).join("") + "-" + hex.slice(8, 10).join("") + "-"
      + hex.slice(10).join("");
  }

  function removeOutboxItem(id) {
    const next = outbox.filter(item => item.id !== id);
    if (next.length !== outbox.length) {
      outbox = next;
      saveOutbox();
    }
  }

  function failOutboxItem(item, error) {
    if (!outbox.some(entry => entry.id === item.id)) return;
    removeOutboxItem(item.id);
    if (typeof onIncoming === "function") {
      onIncoming({
        type: "error",
        id: item.id,
        code: error.code || "send_failed",
        detail: error.message || "The server rejected this message",
        permanent: true
      });
    }
  }

  function handleEvent(event) {
    lastActivity = Date.now();
    if (!event || typeof event !== "object") return;
    if (event.type === "ack" && typeof event.id === "string") {
      removeOutboxItem(event.id);
      return;
    }
    if (event.type === "error" && typeof event.id === "string"
        && (event.code === "bad_request" || event.code === "forbidden")) {
      removeOutboxItem(event.id);
    }
    if (event.type === "ping") return;
    if (event.type === "msg") {
      if (!event.id || seenSet.has(event.id)) return;
      seen.push(event.id);
      if (seen.length > MAX_SEEN) seen = seen.slice(-MAX_SEEN);
      seenSet = new Set(seen);
      putJson(key(SEEN), seen);
      const value = Number(event.seq);
      if (Number.isFinite(value) && value > sequence) {
        sequence = value;
        try {
          global.localStorage.setItem(key(LAST_SEQ), String(sequence));
        } catch {}
      }
    }
    if (typeof onIncoming === "function") onIncoming(event);
  }

  function sendConnection() {
    if (!transport || !token || connecting || typeof transport.connect !== "function") {
      return;
    }
    connecting = true;
    lastActivity = Date.now();
    try {
      transport.connect({
        token,
        getLastSeq: function () { return sequence; },
        onEvent: handleEvent,
        onStatus: handleStatus
      });
    } catch {
      connecting = false;
      scheduleReconnect();
    }
  }

  function scheduleReconnect() {
    if (!token || retryTimer !== null) return;
    const delay = BACKOFF[Math.min(retryIndex, BACKOFF.length - 1)];
    retryIndex = Math.min(retryIndex + 1, BACKOFF.length - 1);
    retryTimer = global.setTimeout(function () {
      retryTimer = null;
      sendConnection();
    }, delay);
  }

  function reconnectNow() {
    if (!transport || !token) return;
    if (retryTimer !== null) {
      global.clearTimeout(retryTimer);
      retryTimer = null;
    }
    connecting = false;
    lastActivity = Date.now();
    if (typeof transport.close === "function") transport.close();
    sendConnection();
  }

  function handleStatus(status) {
    lastActivity = Date.now();
    const value = typeof status === "string" ? status : status && status.status;
    if (value === "online") {
      connecting = false;
      retryIndex = 0;
      resendOutbox();
    } else if (value === "offline") {
      connecting = false;
      scheduleReconnect();
    } else if (value === "connecting") {
      connecting = true;
    }
  }

  async function sendItem(item) {
    if (!transport || typeof transport.send !== "function") return;
    try {
      const result = await transport.send({
        type: "msg",
        id: item.id,
        to: item.to,
        body: item.body,
        ts: item.ts
      });
      if (result && result.type) handleEvent(result);
    } catch (error) {
      if (error && error.permanent) {
        failOutboxItem(item, error);
        return;
      }
      connecting = false;
      scheduleReconnect();
    }
  }

  async function resendOutbox() {
    if (resending || !transport || typeof transport.send !== "function") return;
    resending = true;
    try {
      for (const item of outbox.slice().sort((a, b) => a.ts - b.ts)) {
        await sendItem(item);
      }
    } finally {
      resending = false;
    }
  }

  function sendText(to, body) {
    if (!transport) throw new Error("Call Reliability.init before sending");
    if (typeof to !== "string" || !to || typeof body !== "string") {
      throw new TypeError("to and body must be strings");
    }
    const item = { id: makeId(), to, body, ts: Date.now() };
    outbox.push(item);
    saveOutbox();
    sendItem(item);
    return item.id;
  }

  function setUser(name) {
    if (typeof name !== "string" || !name) throw new TypeError("user is required");
    user = name;
    loadState();
  }

  function connect(value) {
    if (typeof value === "string" && value) token = value;
    retryIndex = 0;
    sendConnection();
  }

  function init(nextTransport, callback) {
    if (!nextTransport) throw new TypeError("transport is required");
    transport = nextTransport;
    onIncoming = typeof callback === "function" ? callback : null;
    user = transport.user
      || global.localStorage.getItem("chat.username")
      || global.localStorage.getItem("username")
      || "default";
    token = transport.token
      || global.localStorage.getItem("token")
      || global.sessionStorage.getItem("token")
      || null;
    loadState();
    lastActivity = Date.now();

    if (!listenersInstalled) {
      global.addEventListener("online", reconnectNow);
      global.document.addEventListener("visibilitychange", function () {
        if (global.document.visibilityState === "visible") reconnectNow();
      });
      listenersInstalled = true;
    }

    if (watchdogTimer !== null) global.clearInterval(watchdogTimer);
    watchdogTimer = global.setInterval(function () {
      if (token && Date.now() - lastActivity >= 10000) reconnectNow();
    }, 1000);

    if (token) sendConnection();
  }

  global.Reliability = {
    init,
    connect,
    setUser,
    sendText,
    lastSeq: function () { return sequence; }
  };
})(window);
