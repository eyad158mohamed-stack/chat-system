const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("client/js/reliability.js", "utf8");

function createReliability(send) {
  const values = new Map();
  const timers = [];
  const events = [];
  let handlers;
  let nextTimer = 1;
  const window = {
    localStorage: {
      getItem: key => values.has(key) ? values.get(key) : null,
      setItem: (key, value) => values.set(key, String(value)),
      removeItem: key => values.delete(key)
    },
    sessionStorage: { getItem: () => null },
    document: { visibilityState: "visible", addEventListener: () => {} },
    addEventListener: () => {},
    setTimeout: callback => { timers.push(callback); return nextTimer++; },
    clearTimeout: () => {},
    setInterval: () => nextTimer++,
    clearInterval: () => {},
    crypto: { randomUUID: () => "message-id-0001" }
  };
  vm.runInNewContext(source, { window, Uint8Array, Date, Set, Map, JSON, Number, Error, TypeError, Array });
  window.Reliability.init({
    user: "alice",
    token: "token",
    connect: options => {
      handlers = options;
      options.onStatus("online");
    },
    send
  }, event => events.push(event));
  return { window, values, timers, events, handlers: () => handlers };
}

async function settle() {
  await new Promise(resolve => setTimeout(resolve, 0));
}

async function main() {
  const rejected = createReliability(async () => {
    const error = new Error("Not a group member");
    error.permanent = true;
    error.code = "forbidden";
    throw error;
  });
  const rejectedId = rejected.window.Reliability.sendText("group:7", "hello");
  await settle();
  assert.equal(rejected.values.get("chat.reliability.outbox.alice"), "[]");
  assert.deepEqual(JSON.parse(JSON.stringify(rejected.events)), [{
    type: "error",
    id: rejectedId,
    code: "forbidden",
    detail: "Not a group member",
    permanent: true
  }]);

  let serverErrorEvents = 0;
  const websocket = createReliability(async env => {
    const errorEvent = { type: "error", id: env.id, code: "forbidden", detail: "Not a group member" };
    websocket.handlers().onEvent(errorEvent);
    const error = new Error(errorEvent.detail);
    error.permanent = true;
    error.code = errorEvent.code;
    throw error;
  });
  websocket.events.push = event => {
    if (event.type === "error") serverErrorEvents += 1;
    return Array.prototype.push.call(websocket.events, event);
  };
  websocket.window.Reliability.sendText("group:7", "hello");
  await settle();
  assert.equal(websocket.values.get("chat.reliability.outbox.alice"), "[]");
  assert.equal(serverErrorEvents, 1);

  const transient = createReliability(async () => {
    const error = new Error("Network unavailable");
    error.permanent = false;
    throw error;
  });
  transient.window.Reliability.sendText("bob", "hello");
  await settle();
  assert.equal(JSON.parse(transient.values.get("chat.reliability.outbox.alice")).length, 1);
  assert.equal(transient.events.length, 0);
  assert.equal(transient.timers.length, 1);
}

main().catch(error => {
  process.stderr.write(error.stack + "\n");
  process.exitCode = 1;
});
