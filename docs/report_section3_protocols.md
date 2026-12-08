## 3. Application-layer protocols (Student 2)

**Shared envelope (JSON, UTF-8, one line)**
- Types: `msg` (`id`, `to`, `body`; server adds `seq`, `from`, `ts`), `ack` (`id`, `seq`), `sync` (`after`), `ping` / `pong`, `hello` (`sid`), `error` (`code`, `detail`, optional `id`).
- `json.dumps(ensure_ascii=False)` escapes quotes, `\n`, `\t`, `\`: one frame / one SSE event = exactly one message, never merged or split.
- Server sets `from` from the login token; id 8-64 chars; body 1-4000 chars; max 16 KB. Bad input -> `error`, connection stays open.

**Protocol A: WebSocket + JSON (`/ws`)**
- One full-duplex TCP connection after an HTTP Upgrade; one envelope per text frame.
- `msg` up, `ack` + `msg` down on the same socket; on (re)connect the client sends `sync {after: lastSeq}`.
- Liveness: server `ping` every 4 s, client `pong`; silent > 9 s = closed.

**Protocol B: HTTP REST + Server-Sent Events**
- Send: `POST /api/messages` (Bearer token); the HTTP response body is the ack (400/401/403/500 on errors).
- Receive: `GET /api/stream` (`text/event-stream`); events `hello`, `msg` (with `id: <seq>`), `ping`.
- Resume: `?after=<lastSeq>` or `Last-Event-ID`; liveness: `POST /api/heartbeat?sid=` every 3 s.

**How they differ**

| | A: WebSocket | B: HTTP + SSE |
|---|---|---|
| Connection | 1 persistent, two-way | 1 request per send + 1 one-way stream |
| Ack | in-band `ack` frame | HTTP response |
| Resume | explicit `sync` message | built in (`Last-Event-ID`) |
| Liveness | ping/pong frames | heartbeat POSTs |
| Bytes sent / 100 B msg | 190 | 458 (HTTP headers) |
| One-way latency (mean, 200 samples, see 5.1) | 1.61 ms | 4.32 ms |

- A wins on latency and bytes: no new request or headers per message, and the gap grows with load (6.2 vs 33.7 ms at 50 clients, see 5.2). B is plain HTTP: easy to debug with `curl`, passes proxies, and resumes by itself.
