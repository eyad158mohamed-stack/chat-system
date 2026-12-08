/*
  client/js/app.js
  Owner: Student 4 (UI, Monitoring & Evaluation)

  Everything the user sees on the phone. Uses only the teammates' public functions:
    S3 account.js     window.ChatAccount: register, login, logout, getToken,
                      listUsers, listGroups, createGroup
    S1 reliability.js Reliability.init, Reliability.sendText, Reliability.lastSeq
    S2 transport      createTransport("ws" | "sse")

  Sections:
    1. State             5. Chat list           8. Connection status
    2. Helpers           6. New group           9. Settings + logout
    3. Chat logs         7. Chat view          10. Start
    4. Login / Register
*/
"use strict";

// ===== 1. State ===========================================================
let me = null;                 // my username
const chats = new Map();       // chatKey -> [messages]  (one separate log per chat)
const unread = new Map();      // chatKey -> number of unread messages
let currentChat = null;        // chatKey of the open chat, or null
let users = [];                // [{name, online}]      from account.js
let groups = [];               // [{id, name, members}] from account.js
let refreshTimer = null;

// ===== 2. Helpers =========================================================
const $ = (id) => document.getElementById(id);
const Account = window.ChatAccount;            // Student 3's account.js

// reliability.js (S1) reads the user and token from these two keys
function saveSession(username, token) {
  localStorage.setItem("username", username);
  localStorage.setItem("token", token);
}
function clearSession() {
  localStorage.removeItem("username");
  localStorage.removeItem("token");
}

// Show one screen, hide all the others
function showScreen(name) {
  for (const screen of document.querySelectorAll(".screen")) {
    screen.hidden = screen.id !== "screen-" + name;
  }
}

// THE graded rule (Appendix A): which chat does this message belong to?
// Group message -> "group:7".  Direct message -> the OTHER person's name.
function chatKeyOf(msg) {
  if (msg.to.startsWith("group:")) return msg.to;
  return msg.from === me ? msg.to : msg.from;
}

function chatTitle(key) {
  if (key.startsWith("group:")) {
    const group = groups.find((g) => "group:" + g.id === key);
    return group ? group.name : key;
  }
  return key;
}

function formatTime(ts) {
  return new Date(ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// ===== 3. Chat logs =======================================================
// Put a message into the right log. Each log is sorted by seq;
// my pending messages (no seq yet) stay at the end until acked.
function addToLog(msg) {
  const key = chatKeyOf(msg);
  const log = chats.get(key) || [];
  const index = log.findIndex((m) => m.id === msg.id);
  if (index >= 0) log[index] = msg;   // server copy replaces my "sending..." copy
  else log.push(msg);
  const rank = (m) => (typeof m.seq === "number" ? m.seq : Number.MAX_SAFE_INTEGER);
  log.sort((a, b) => rank(a) - rank(b));
  chats.set(key, log);
  return key;
}

// Keep the logs on this phone so they survive a page reload.
// Only messages with a seq are saved: S1's outbox keeps and resends pending
// ones, and failed ones were never stored by the server.
function storageKey() {
  return "chatlogs:" + me;
}
function saveLogs() {
  const confirmed = [...chats].map(([key, log]) => [key, log.filter((m) => typeof m.seq === "number")]);
  localStorage.setItem(storageKey(), JSON.stringify(confirmed));
}
function loadLogs() {
  chats.clear();
  const saved = localStorage.getItem(storageKey());
  if (saved) for (const [key, log] of JSON.parse(saved)) chats.set(key, log);
}

// The server refused one of my messages for good (bad_request, forbidden).
// S1's Reliability has already removed it from the outbox, so it will never
// be acked: show it as failed instead of "sending..." forever.
// Errors without an id (e.g. server_error) are retried by the outbox: ignore.
function markFailed(err) {
  if (typeof err.id !== "string") return;
  for (const [key, log] of chats) {
    const msg = log.find((m) => m.id === err.id && m.pending);
    if (!msg) continue;                           // already failed or acked: nothing to do
    msg.pending = false;
    msg.failed = err.detail || err.code || "rejected by the server";
    if (key === currentChat && !$("screen-chat").hidden) renderMessages();
    return;
  }
}

// Called by S1's Reliability for every NEW message (already de-duplicated)
function onIncoming(msg) {
  if (msg && msg.type === "error") return markFailed(msg);
  if (!msg || msg.type !== "msg") return;
  const key = addToLog(msg);
  saveLogs();
  if (key === currentChat && !$("screen-chat").hidden) {
    renderMessages();
  } else if (msg.from !== me) {
    unread.set(key, (unread.get(key) || 0) + 1);
  }
  renderChatList();
}

// ===== 4. Login / Register ================================================
async function submitLogin(isRegister) {
  const user = $("login-user").value.trim();
  const pass = $("login-pass").value;
  $("login-error").textContent = "";
  if (!user || !pass) {
    $("login-error").textContent = "Enter a username and a password";
    return;
  }
  try {
    if (isRegister) await Account.register(user, pass);   // S3: creates the account
    const result = await Account.login(user, pass);       // S3: returns {token}
    saveSession(user, result.token);
    startApp(user);
  } catch (err) {
    $("login-error").textContent = err.message;    // S3's error text
  }
}

$("btn-login").onclick = () => submitLogin(false);
$("btn-register").onclick = () => submitLogin(true);
$("login-pass").addEventListener("keydown", (e) => {
  if (e.key === "Enter") submitLogin(false);
});

// ===== 5. Chat list =======================================================
async function refreshLists() {
  try {
    users = await Account.listUsers();
    groups = await Account.listGroups();
  } catch (err) {
    return;                                       // offline: keep the old lists
  }
  renderChatList();
}

function renderChatList() {
  const entries = [
    ...groups.map((g) => ({ key: "group:" + g.id, name: g.name, isGroup: true })),
    ...users.filter((u) => u.name !== me)
            .map((u) => ({ key: u.name, name: u.name, online: u.online })),
  ];
  // A chat that has messages but is not in the lists yet still gets a row
  for (const key of chats.keys()) {
    if (!entries.some((e) => e.key === key)) {
      entries.push({ key, name: chatTitle(key), isGroup: key.startsWith("group:") });
    }
  }

  const list = $("chat-list");
  list.innerHTML = "";                            // clear (no user text here)
  for (const entry of entries) {
    const li = document.createElement("li");

    const icon = document.createElement("span");
    if (entry.isGroup) {
      icon.className = "group-icon";
      icon.textContent = "#";
    } else {
      icon.className = "online-dot" + (entry.online ? " on" : "");
    }

    const name = document.createElement("span");
    name.className = "name";
    name.dir = "auto";
    name.textContent = entry.name;                // textContent: never HTML
    li.append(icon, name);

    const count = unread.get(entry.key) || 0;
    if (count > 0) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = count;
      li.append(badge);
    }

    li.onclick = () => openChat(entry.key);
    list.append(li);
  }
}

$("btn-settings").onclick = () => {
  const proto = localStorage.getItem("proto") || "ws";
  for (const radio of document.querySelectorAll('input[name="proto"]')) {
    radio.checked = radio.value === proto;
  }
  showScreen("settings");
};

// ===== 6. New group =======================================================
$("btn-new-group").onclick = () => {
  $("group-name").value = "";
  $("group-error").textContent = "";
  const list = $("member-list");
  list.innerHTML = "";
  for (const user of users.filter((u) => u.name !== me)) {
    const li = document.createElement("li");
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = user.name;
    const text = document.createElement("span");
    text.textContent = user.name;
    label.append(box, text);
    li.append(label);
    list.append(li);
  }
  showScreen("newgroup");
};

$("btn-create-group").onclick = async () => {
  const name = $("group-name").value.trim();
  const members = [...document.querySelectorAll("#member-list input:checked")]
    .map((box) => box.value);
  if (!name) {
    $("group-error").textContent = "Enter a group name";
    return;
  }
  if (members.length < 2) {
    $("group-error").textContent = "Pick at least 2 other members (3 people in total)";
    return;
  }
  try {
    await Account.createGroup(name, members);     // S3 adds me automatically
    await refreshLists();
    showScreen("list");
  } catch (err) {
    $("group-error").textContent = err.message;
  }
};

$("btn-newgroup-back").onclick = () => showScreen("list");

// ===== 7. Chat view =======================================================
function openChat(key) {
  currentChat = key;
  unread.delete(key);
  $("chat-title").textContent = chatTitle(key);
  showScreen("chat");
  renderMessages();
}

function renderMessages() {
  const box = $("messages");
  box.innerHTML = "";                             // clear (no user text here)
  for (const msg of chats.get(currentChat) || []) box.append(makeBubble(msg));
  box.scrollTop = box.scrollHeight;               // show the newest message
}

function makeBubble(msg) {
  const mine = msg.from === me;
  const bubble = document.createElement("div");
  bubble.className = "bubble" + (mine ? " mine" : "") + (msg.failed ? " failed" : "");

  if (!mine && currentChat.startsWith("group:")) {  // sender name in groups
    const sender = document.createElement("div");
    sender.className = "sender";
    sender.textContent = msg.from;
    bubble.append(sender);
  }

  const body = document.createElement("div");
  body.className = "body";
  body.dir = "auto";                              // Arabic reads right-to-left
  body.textContent = msg.body;                    // NEVER innerHTML: exactly as typed

  const meta = document.createElement("div");
  meta.className = "meta";
  let state = "";
  if (mine) state = msg.failed ? " · failed: " + msg.failed : msg.pending ? " · sending..." : " · sent";
  meta.textContent = formatTime(msg.ts) + state;   // textContent: the server text is not HTML

  bubble.append(body, meta);
  return bubble;
}

$("composer").addEventListener("submit", (e) => {
  e.preventDefault();                             // a form would reload the page
  const body = $("composer-text").value;          // sent exactly as typed
  if (body.trim() === "") return;
  const id = Reliability.sendText(currentChat, body);   // S1: outbox + retry until ack
  addToLog({ id, from: me, to: currentChat, body, ts: Date.now(), pending: true });
  $("composer-text").value = "";
  renderMessages();
});

$("btn-chat-back").onclick = () => {
  currentChat = null;
  renderChatList();
  showScreen("list");
};

// ===== 8. Connection status ===============================================
// Called by the transport: "online" | "connecting" | "offline"
function onStatus(status) {
  for (const id of ["list-status", "chat-status"]) {
    $(id).className = "status-dot " + status;
  }
  if (status === "online") refreshLists();        // after a reconnect: fresh lists
}

// Reliability (S1) keeps the transport's onStatus for itself, so we wrap the
// transport: every status goes to Reliability AND to the status dots above.
function withStatusDots(transport) {
  return {
    user: me,                                     // Reliability reads these two
    token: localStorage.getItem("token"),
    connect(handlers) {
      transport.connect({
        ...handlers,
        onStatus(status) {
          onStatus(typeof status === "string" ? status : status && status.status);
          handlers.onStatus(status);
        },
      });
    },
    send: (envelope) => transport.send(envelope),
    close: () => transport.close(),
  };
}

// ===== 9. Settings + logout ===============================================
for (const radio of document.querySelectorAll('input[name="proto"]')) {
  radio.onchange = () => {
    localStorage.setItem("proto", radio.value);   // S2's createTransport reads this
    location.reload();                            // reconnect with the new protocol;
  };                                              // outbox + lastSeq are kept by S1
}

$("btn-settings-back").onclick = () => showScreen("list");

$("btn-logout").onclick = async () => {
  try { await Account.logout(); } catch (err) { /* logged out locally anyway */ }
  localStorage.removeItem(storageKey());          // next user starts clean
  clearSession();
  location.reload();
};

// ===== 10. Start ==========================================================
function startApp(username) {
  me = username;
  loadLogs();
  $("settings-user").textContent = me;
  const proto = localStorage.getItem("proto") || "ws";
  Reliability.init(withStatusDots(createTransport(proto)), onIncoming);
  refreshLists();
  clearInterval(refreshTimer);
  refreshTimer = setInterval(refreshLists, 5000); // online dots + new groups update live
  renderChatList();
  showScreen("list");
}

const savedUser = localStorage.getItem("username");
if (localStorage.getItem("token") && savedUser && Account.getToken()) startApp(savedUser);
else showScreen("login");