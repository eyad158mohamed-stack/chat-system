/* index.js - Owner: Student 2.  Picks the protocol. Load AFTER ws.js and sse.js. */
(function () {
  window.getProtocol = function () {
    try { return localStorage.getItem("proto") === "sse" ? "sse" : "ws"; } catch (_) { return "ws"; }
  };
  window.setProtocol = function (kind) {
    try { localStorage.setItem("proto", kind === "sse" ? "sse" : "ws"); } catch (_) {}
  };
  window.createTransport = function (kind) {
    kind = kind || window.getProtocol();
    return kind === "sse" ? new window.SSETransport() : new window.WSTransport();
  };
})();
