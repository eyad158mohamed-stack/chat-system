# Real-Time Client-Server Messaging System — Design Report

CSEN 503 Winter 2026 · Team: Mahmoud Nasralla (S1), Omar Sherif (S2), Eyad Mohamed (S3), Aly Waleed Mohamed Mostafa (S4)

## 1. Overview and architecture

- **Goal:** phones on one Wi-Fi chat in real time through a laptop server; nothing lost, duplicated or reordered.
- **Stack:** Python 3.12 + FastAPI + SQLite on the laptop (port 8000); one mobile web page (HTML/CSS/JS) opened from a QR code; protocol **A** (WebSocket) or **B** (HTTP POST + SSE), chosen in Settings.
- **Extras:** registration with stored history, group chat, live monitoring dashboard (`/dashboard`).

<img class="fig" src="architecture.svg" alt="Architecture: phones connect over Wi-Fi to the FastAPI server (protocols, core router, SQLite storage, metrics)">

## 2. Network and transport layer decisions (Student 1)

- **Network:** the laptop runs the server on port 8000 bound to `0.0.0.0`; phones join the same Wi-Fi or hotspot and open the address from the QR code.
- **Transport:** both protocols run over TCP (WebSocket = one two-way connection; B = one POST per message + one SSE stream). TCP orders packets while a connection lives; the application recovers when a phone or the server disconnects.
- **Safe ack:** the router writes the message to SQLite **before** the ack. A retry reuses the same unique `id`, so the server returns the original `seq` without storing or delivering a second copy.
- **Reconnect and resume:** the browser keeps unacked messages in a per-user `localStorage` outbox and resends them; it remembers received ids (de-dup) and the latest `seq`, and after reconnecting asks for everything after it (`sync` on A, `after` / `Last-Event-ID` on B). Errors that retrying cannot fix (`bad_request`, `forbidden`) leave the outbox and are shown as failed.
- **Slow or dead clients:** each session has a bounded send queue (a full queue closes that session so one slow phone never blocks others); the server pings every 4 s and closes a session after 9 s of silence.
- **Limit:** this covers dropped connections and retries while the server and its database stay up; the database is not replicated.

## 3. Application-layer protocols A and B (Student 2)

### Shared envelope (JSON, UTF-8, one line)

- Types: `msg` (`id`, `to`, `body`; server adds `seq`, `from`, `ts`), `ack` (`id`, `seq`), `sync` (`after`), `ping` / `pong`, `hello` (`sid`), `error` (`code`, `detail`, optional `id`).
- `json.dumps(ensure_ascii=False)` escapes quotes, `\n`, `\t`, `\`: one frame / one SSE event = exactly one message, never merged or split.
- Server sets `from` from the login token; id 8-64 chars; body 1-4000 chars; max 16 KB. Bad input -> `error`, connection stays open.

### Protocol A: WebSocket + JSON (`/ws`)

- One full-duplex TCP connection after an HTTP Upgrade; one envelope per text frame.
- `msg` up, `ack` + `msg` down on the same socket; on (re)connect the client sends `sync {after: lastSeq}`.
- Liveness: server `ping` every 4 s, client `pong`; silent > 9 s = closed.

### Protocol B: HTTP REST + Server-Sent Events

- Send: `POST /api/messages` (Bearer token); the HTTP response body is the ack (400/401/403/500 on errors).
- Receive: `GET /api/stream` (`text/event-stream`); events `hello`, `msg` (with `id: <seq>`), `ping`.
- Resume: `?after=<lastSeq>` or `Last-Event-ID`; liveness: `POST /api/heartbeat?sid=` every 3 s.

### How they differ

| | A: WebSocket | B: HTTP + SSE |
|---|---|---|
| Connection | 1 persistent, two-way | 1 request per send + 1 one-way stream |
| Ack | in-band `ack` frame | HTTP response |
| Resume | explicit `sync` message | built in (`Last-Event-ID`) |
| Liveness | ping/pong frames | heartbeat POSTs |
| Bytes sent / 100 B msg | 190 | 458 (HTTP headers) |
| One-way latency (mean, 200 samples, see 5.1) | 1.61 ms | 4.32 ms |

- A wins on latency and bytes: no new request or headers per message, and the gap grows with load (6.2 vs 33.7 ms at 50 clients, see 5.2). B is plain HTTP: easy to debug with `curl`, passes proxies, and resumes by itself.

## 4. Additional features (Student 3)

- **Registration and persistent history:** `POST /api/register` and `POST /api/login` store passwords as PBKDF2-HMAC-SHA256 hashes (600,000 iterations) with random 16-byte salts. Login issues a random token stored in SQLite and saved by the browser, so a server restart does not invalidate it. Messages are stored once with a unique `msg_id` and increasing `seq`; clients can sync stored history after reconnecting.
- **Group chat:** `POST /api/groups` accepts names of 1–80 characters. The server deduplicates member names, counts the creator, and returns HTTP 422 if the group has fewer than three unique members. It verifies that members exist and creates the group and memberships in one transaction. Group messages use `group:<id>`; non-members receive HTTP 403.
- **Design decision:** Direct and group messages share one `messages` table and the same sequence, acknowledgement, synchronization, and de-duplication logic. Offline group members can retrieve stored messages after reconnecting.
- **Limits:** Tokens do not expire, and there is no server-side logout or token-revocation endpoint; client logout clears only its local token. History sync is limited to 500 messages per request, and SQLite is a single-server store.

## 5. Performance evaluation

- **Setup (all):** HP 15-da1xxx laptop (i5-8265U, 16 GB), Windows 11, Python 3.12; bots (`benchmarks/bots.py`) on the server laptop (loopback, 0 m), same clock → exact one-way latency; 0 messages lost in every run; CSV + charts in `benchmarks/results/`.

### 5.1 Protocol comparison (A vs B)

- 2 bots, 100 messages each way (200 samples), body 100 B and 1 KB; one-way latency and bytes sent per message:

| Protocol | Body | Mean (ms) | Median (ms) | p95 (ms) | Bytes/msg |
|---|---|---|---|---|---|
| A: WebSocket | 100 B | 1.61 | 1.62 | 2.10 | 190 |
| B: HTTP + SSE | 100 B | 4.32 | 4.12 | 5.15 | 458 |
| A: WebSocket | 1 KB | 1.26 | 1.24 | 1.82 | 1114 |
| B: HTTP + SSE | 1 KB | 4.57 | 4.28 | 5.51 | 1383 |

- **Why:** B is ~3× slower and sends ~270 extra bytes: each send is a new HTTP request with headers and a token check; A reuses one open connection (6–8 byte frame header).
- **Real phones on Wi-Fi** (`/rtt.html`, round trip send → ack on the phone's own clock, 2 phones 1 m from the router, 40 messages per protocol per phone = 80 samples each): A median 18 ms, p95 46 ms; B median 27 ms, p95 248 ms (laptop browser on loopback: A 1.3 ms, B 3.9 ms). Wi-Fi adds ~15 ms per round trip; B stays ~1.5× slower with a long tail because every message is a new HTTP request. Means are 39 / 49 ms: one A sample of 1.5 s, most likely a phone waking its Wi-Fi radio. Per-phone results: `benchmarks/results/phones_summary.csv`.

### 5.2 Scalability and 5.3 Group vs one-to-one

- **5.2:** N = 2, 5, 10, 25, 50 bots, each 1 msg/s for 30 s to a random peer. Throughput grows linearly (45 msg/s at N = 50, all delivered). A stays low (mean 3.2 → 6.2 ms, p95 5 → 14 ms); B grows from N = 10 (mean 8.9 → 33.7 ms, p95 17 → 67 ms). Server CPU < 2 % (psutil), so CPU is not the limit: B's extra HTTP request per message queues on the single event loop.
- **5.3:** 2 (= one-to-one), 3, 10, 25 members, 100 messages each, Protocol A; latency until the last member has it:

| Members | 2 (DM) | 3 | 10 | 25 |
|---|---|---|---|---|
| Mean / p95 to last member (ms) | 1.26 / 1.92 | 2.01 / 2.43 | 2.23 / 2.95 | 3.29 / 4.16 |
| Server processing (ms) | 0.71 | 1.19 | 1.05 | 1.15 |

- **Why:** delivery grows with members (one send per session), but server time stays ~1 ms: a group message is stored **once** (`group:id`), so database cost is flat.

<div class="charts"><img src="../benchmarks/results/scalability.png" alt="Scalability"><img src="../benchmarks/results/groups.png" alt="Group vs one-to-one"></div>

## 6. How to run and team contributions

- **Run:** `python -m venv .venv` → activate → `pip install -r requirements.txt` → `python run.py` → scan the QR code on each phone (details: `README.md`).
- **Team:** S1 Mahmoud Nasralla: core server + reliable delivery · S2 Omar Sherif: protocols A and B · S3 Eyad Mohamed: registration, storage, groups · S4 Aly Waleed Mohamed Mostafa: UI, monitoring, evaluation, README, report.
