# Application-layer protocols (Owner: Student 2)

The chat runs on **two different application-layer protocols** that carry the same JSON *envelope*.
Both run at the same time on one server. Each phone picks one, and a phone on A can chat with a phone on B,
because both feed the same core (Student 1's router).

| | **Protocol A: WebSocket + JSON** | **Protocol B: HTTP REST + SSE** |
|---|---|---|
| Endpoint(s) | `GET /ws?token=<token>` (upgrades to WebSocket) | `POST /api/messages`, `GET /api/stream?token=&after=`, `POST /api/heartbeat?sid=` |
| Transport use | 1 TCP connection, full duplex | Upstream: 1 HTTP request per message. Downstream: 1 long-lived HTTP response (`text/event-stream`) |
| Framing | 1 WebSocket text frame = 1 JSON envelope | Upstream: HTTP body = 1 envelope. Downstream: SSE event = `id:` / `event:` / `data:` lines + a blank line |
| Ack | `{"type":"ack"}` frame on the same socket | the HTTP response body of the POST |
| Missed messages | client sends `{"type":"sync","after":N}` | `?after=N` in the URL, or the `Last-Event-ID` header (header wins) |
| Liveness | server `ping` frame every 4 s, client answers `pong` | client `POST /api/heartbeat?sid=` every 3 s; server `ping` events |
| Auth | token in the URL query (browsers cannot set WebSocket headers) | `Authorization: Bearer <token>` on POSTs; token in the URL for the stream (EventSource cannot set headers) |

## 1. The envelope (JSON, UTF-8, always ONE line)

| `type` | Direction | Fields | Meaning |
|---|---|---|---|
| `msg` (send) | client -> server | `id`, `to`, `body` (`ts` optional, ignored) | "deliver this text to `to`". `id`: 8-64 chars, made by the client. `to`: a username (1-32 of letters, digits, `_ . -`) or `group:<number>`. `body`: 1-4000 chars, kept exactly as typed |
| `msg` (deliver) | server -> client | `id`, `seq`, `from`, `to`, `body`, `ts` | a message for you. `seq` = global order number. `from` is set by the SERVER from the login token. `ts` = server time (ms) |
| `ack` | server -> sender | `id`, `seq` | "message `id` is saved as number `seq`". Sent only after the database commit |
| `sync` | client -> server (A only) | `after` | "send me every message with `seq` > `after`" |
| `ping` | server -> client | none | "are you alive?" Sent by Student 1's heartbeat every 4 s |
| `pong` | client -> server (A only) | none | "yes, alive". Keeps a silent phone from being dropped |
| `hello` | server -> client (B only) | `sid` | first event on a stream: your stream id, used by `/api/heartbeat?sid=` |
| `error` | server -> client | `code`, `detail`, optional `id` | `code` = `bad_request` / `forbidden` / `unauthorized` / `server_error`. If `id` is present the server refused that message for good, so the client stops retrying it |

### Rules
1. `encode()` = `json.dumps(obj, ensure_ascii=False, separators=(",", ":"))`. Quotes, backslashes, newlines and tabs are escaped, so an envelope never contains a raw newline. One frame / one `data:` line = one message: messages can never merge or split.
2. The server ignores any `from` or `seq` sent by a client. Frames over 16 KB are rejected.
3. A bad envelope gets an `error` reply. The connection stays open and other users are not affected.
4. The same `id` sent again (a retry) is acked again with the same `seq` and delivered only once (UNIQUE `msg_id` in Student 3's database).
5. Order is by `seq`. A client remembers the highest `seq` it has seen and asks for everything after it when it reconnects. Clients ignore ids they have already shown (Student 1's `reliability.js`).
6. Liveness: Student 1's heartbeat closes any session that has said nothing for 9 s. On A, any frame (including `pong`) counts; on B, `/api/heartbeat` counts.

## 2. Protocol A example
```
-> {"type":"sync","after":41}
<- {"type":"msg","id":"9f..","seq":42,"from":"alice","to":"bob","body":"hi\nthere","ts":1733200000123}
<- {"type":"ping"}
-> {"type":"pong"}
-> {"type":"msg","id":"c1d2e3f4a5b6","to":"alice","body":"hello"}
<- {"type":"ack","id":"c1d2e3f4a5b6","seq":43}
-> {"type":"msg","id":"0a0b0c0d0e0f","to":"group:9","body":"hi"}
<- {"type":"error","code":"forbidden","detail":"Sender is not a member of this group","id":"0a0b0c0d0e0f"}
```

## 3. Protocol B example
```
POST /api/messages            Authorization: Bearer <token>
{"type":"msg","id":"c1d2e3f4a5b6","to":"alice","body":"hello"}
-> 200 {"type":"ack","id":"c1d2e3f4a5b6","seq":43}     (400 / 401 / 403 / 500 + error envelope on problems)

GET /api/stream?token=<token>&after=41
retry: 1000

event: hello
data: {"type":"hello","sid":"3fa9..."}

id: 42
event: msg
data: {"type":"msg","id":"9f..","seq":42,"from":"alice","to":"bob","body":"hi\nthere","ts":1733200000123}

event: ping
data: {"type":"ping"}

POST /api/heartbeat?sid=3fa9...   Authorization: Bearer <token>      -> 204   (every 3 s)
```

## 4. Measured difference (benchmarks/bots.py, 100 messages, laptop loopback, real server + SQLite)

| Body | Protocol | Round trip send->ack (mean) | One-way (mean) | Bytes sent per message |
|---|---|---|---|---|
| 100 chars | A: WebSocket | 0.90 ms | 0.82 ms | 187 |
| 100 chars | B: HTTP + SSE | 1.58 ms | 2.03 ms | 454 |
| 1000 chars | A: WebSocket | 0.47 ms | 0.42 ms | 1087 |
| 1000 chars | B: HTTP + SSE | 1.75 ms | 2.14 ms | 1355 |

Re-run on the demo Wi-Fi: `python benchmarks/bots.py --host <laptop-ip>:8000 --n 100 --size 100`.

## 5. Known limits
- Plain HTTP/WS (no TLS): tokens and messages are readable on the Wi-Fi. Fine for a LAN demo, not for production.
- Tokens appear in URLs (`/ws?token=`, `/api/stream?token=`), so they can end up in logs.
- SSE is one-way: every send is a new HTTP request with full headers (more bytes, more latency).
- The browser's EventSource auto-retry is switched off on purpose: Student 1's `reliability.js` decides when to reconnect.
