/* sse.js - Owner: Student 2.   PROTOCOL B client: HTTP REST (send) + Server-Sent Events (receive).
 * Same interface as ws.js. Receiving = EventSource on /api/stream. Sending = fetch POST /api/messages
 * (the HTTP response body IS the ack). A heartbeat POST every 3 s tells the server we are alive. */
(function () {
  function SSETransport() {
    var es = null, hb = null, sid = null, opts = null, status = "offline", gen = 0;

    function setStatus(s) {
      if (s === status) return;
      status = s;
      if (opts && opts.onStatus) opts.onStatus(s);
    }
    function authHeader() { return { "Authorization": "Bearer " + opts.token }; }
    function stopHeartbeat() { if (hb) { clearInterval(hb); hb = null; } sid = null; }

    this.connect = function (o) {
      opts = o;
      closeStream();
      var myGen = ++gen;
      setStatus("connecting");
      es = new EventSource("/api/stream?token=" + encodeURIComponent(o.token) +
                           "&after=" + encodeURIComponent(o.getLastSeq()));
      var src = es;

      src.onopen = function () { if (myGen === gen) setStatus("online"); };

      function emit(e) {
        if (myGen !== gen) return;
        try { if (opts.onEvent) opts.onEvent(JSON.parse(e.data)); } catch (_) {}
      }
      src.addEventListener("msg", emit);
      src.addEventListener("ping", emit);
      src.addEventListener("hello", function (e) {         // server tells us our session id
        if (myGen !== gen) return;
        try { sid = JSON.parse(e.data).sid; } catch (_) { return; }
        stopHeartbeatTimerOnly();
        hb = setInterval(function () {
          fetch("/api/heartbeat?sid=" + encodeURIComponent(sid),
                { method: "POST", headers: authHeader() }).catch(function () {});
        }, 3000);
      });
      src.onerror = function () {
        if (myGen !== gen) return;
        closeStream();                     // stop the browser's own auto-retry: reliability.js reconnects
        setStatus("offline");
      };
    };

    function stopHeartbeatTimerOnly() { if (hb) { clearInterval(hb); hb = null; } }

    this.send = function (env) {
      return new Promise(function (resolve, reject) {
        var ctl = new AbortController();
        var timer = setTimeout(function () { ctl.abort(); }, 5000);
        fetch("/api/messages", {
          method: "POST", signal: ctl.signal,
          headers: Object.assign({ "Content-Type": "application/json" }, authHeader()),
          body: JSON.stringify(env)
        }).then(function (res) {
          clearTimeout(timer);
          return res.json().catch(function () { return {}; }).then(function (data) {
            if (res.ok) return resolve(data);                       // data = the ack
            var err = new Error(data.detail || ("HTTP " + res.status));
            err.permanent = (res.status === 400 || res.status === 403);   // retrying cannot help
            err.code = data.code; reject(err);
          });
        }).catch(function (e) {
          clearTimeout(timer);
          e.permanent = false; reject(e);                           // network problem -> outbox retries
        });
      });
    };

    function closeStream() {
      gen++;
      if (es) { try { es.close(); } catch (_) {} es = null; }
      stopHeartbeat();
    }
    this.close = function () { closeStream(); setStatus("offline"); };
  }
  window.SSETransport = SSETransport;
})();
