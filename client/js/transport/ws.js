/* ws.js - Owner: Student 2.   PROTOCOL A client: WebSocket + JSON.
 * Interface (same as sse.js):  connect({token,getLastSeq,onEvent,onStatus}) / send(env)->Promise<ack> / close()
 * This file never reconnects by itself: S1's reliability.js decides when to call connect() again. */
(function () {
  function WSTransport() {
    var ws = null, opts = null, status = "offline", gen = 0;
    var pending = new Map();               // msg id -> {resolve, reject, timer}

    function setStatus(s) {
      if (s === status) return;
      status = s;
      if (opts && opts.onStatus) opts.onStatus(s);
    }
    function rejectAll(why, permanent) {
      pending.forEach(function (p) { clearTimeout(p.timer); var e = new Error(why); e.permanent = !!permanent; p.reject(e); });
      pending.clear();
    }

    this.connect = function (o) {
      opts = o;
      closeSocket();
      var myGen = ++gen;                   // events from older sockets are ignored
      setStatus("connecting");
      var scheme = location.protocol === "https:" ? "wss://" : "ws://";
      var sock = new WebSocket(scheme + location.host + "/ws?token=" + encodeURIComponent(o.token));
      ws = sock;

      sock.onopen = function () {
        if (myGen !== gen) return;
        setStatus("online");
        sock.send(JSON.stringify({ type: "sync", after: o.getLastSeq() }));   // ask for what I missed
      };
      sock.onmessage = function (e) {
        if (myGen !== gen) return;
        var ev;
        try { ev = JSON.parse(e.data); } catch (_) { return; }
        if (ev.type === "ack") {           // resolves the promise of send()
          var p = pending.get(ev.id);
          if (p) { clearTimeout(p.timer); pending.delete(ev.id); p.resolve(ev); }
          return;
        }
        if (ev.type === "ping") {          // server checks we are alive: answer at once
          try { sock.send('{"type":"pong"}'); } catch (_) {}
        }
        if (ev.type === "error" && ev.id && pending.has(ev.id)) {   // server refused this message for good
          var q = pending.get(ev.id);
          clearTimeout(q.timer); pending.delete(ev.id);
          var err = new Error(ev.detail || ev.code); err.permanent = true; err.code = ev.code;
          q.reject(err);
        }
        if (o.onEvent) o.onEvent(ev);      // msg, ping, error ...
      };
      sock.onclose = function () {
        if (myGen !== gen) return;
        rejectAll("connection closed", false);
        setStatus("offline");
      };
      sock.onerror = function () { /* onclose always follows */ };
    };

    this.send = function (env) {
      return new Promise(function (resolve, reject) {
        if (!ws || ws.readyState !== 1) { var e0 = new Error("not connected"); e0.permanent = false; return reject(e0); }
        var timer = setTimeout(function () {
          pending.delete(env.id);
          var e = new Error("ack timeout"); e.permanent = false; reject(e);   // outbox will retry
        }, 5000);
        pending.set(env.id, { resolve: resolve, reject: reject, timer: timer });
        try { ws.send(JSON.stringify(env)); }
        catch (e) { clearTimeout(timer); pending.delete(env.id); reject(e); }
      });
    };

    function closeSocket() {
      gen++;                               // invalidate handlers of the old socket
      if (ws) { try { ws.close(); } catch (_) {} ws = null; }
      rejectAll("closed", false);
    }
    this.close = function () { closeSocket(); setStatus("offline"); };
  }
  window.WSTransport = WSTransport;
})();
