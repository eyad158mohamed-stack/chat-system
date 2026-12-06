# Real-Time Client-Server Messaging System — Design Report

CSEN 503 Winter 2026 · Team: Mahmoud Nasralla (S1), Omar Sherif (S2), Eyad Mohamed (S3), Aly Waleed Mohamed Mostafa (S4)

## 1. Overview and architecture

- **Goal:** phones on one Wi-Fi chat in real time through a laptop server; no message lost, duplicated or reordered.
- **Stack:** Python 3.12 + FastAPI on `0.0.0.0:8000`, SQLite; client = one mobile web page (HTML/CSS/JS), opened from a QR code.
- **Protocols** (switch in Settings): **A** = WebSocket + JSON, **B** = HTTP POST + Server-Sent Events. Ack only after the message is saved; client outbox + resend; global `seq`, unique `id`.
- **Extra features:** registration with stored history, group chat. **Monitoring:** live dashboard at `/dashboard`.

<img class="fig" src="architecture.svg" alt="Architecture: phones connect over Wi-Fi to the FastAPI server (protocols, core router, SQLite storage, metrics)">

## 2. Network and transport layer decisions *(Student 1)*

- *(S1: LAN / hotspot setup, why TCP, reliability: ack after commit, outbox + resend, de-dup, `seq` + sync, heartbeats and timeouts.)*

## 3. Application-layer protocols A and B *(Student 2)*

- *(S2: message types and fields, rules for A and B, and a comparison table.)*

## 4. Additional features *(Student 3)*

- *(S3: registration/storage and group chat: what, how (design decision), known limits.)*

## 5. Performance evaluation

- **Common setup:** demo laptop *(model, CPU)*, Python 3.12, demo phone hotspot, nothing else heavy running; 100 samples per setting (20 for real phones). Bots (`benchmarks/bots.py`) share the server's clock, so one-way latency is exact; phones use round-trip time (send → ack). CSV + PNG per experiment in `benchmarks/results/`.

### 5.1 Protocol comparison (A vs B)

- **Setup:** 2 bots, 100 messages each way, body 100 B, then 1 KB; plus 4 real phones, 20 messages per protocol, distance *(… m)* from the hotspot.
- **Measured:** mean / median / p95 latency (ms) and bytes on the wire per message.

| Protocol | Body | Mean (ms) | Median (ms) | p95 (ms) | Bytes/msg |
|---|---|---|---|---|---|
| A: WebSocket | 100 B | – | – | – | – |
| B: HTTP + SSE | 100 B | – | – | – | – |
| A: WebSocket | 1 KB | – | – | – | – |
| B: HTTP + SSE | 1 KB | – | – | – | – |

- **Explanation:** *(expected: B pays for a new HTTP request and headers per send; A reuses one open connection with small frames.)*

### 5.2 Scalability

- **Setup:** N = 2, 5, 10, 25, 50 bots, each sends 1 message/s for 30 s to a random peer, on both protocols.
- **Measured:** mean / p95 latency, total throughput (msg/s), server CPU % (psutil).
- *(Chart: latency vs N for A and B, side by side with CPU % vs N.)*
- **Explanation:** *(where latency starts to grow and why: single event loop, one SQLite commit per message, HTTP overhead on B.)*

### 5.3 Additional feature: group vs one-to-one

- **Setup:** group size 2 (one-to-one), 3, 10, 25 members; 100 messages; Protocol A.
- **Measured:** latency until the last member receives the message; server processing time per message.

| Members | Mean to last member (ms) | p95 (ms) | Server processing (ms) |
|---|---|---|---|
| 2 (DM) | – | – | – |
| 3 | – | – | – |
| 10 | – | – | – |
| 25 | – | – | – |

- **Explanation:** *(expected: fan-out cost grows with the number of members; the message is stored once, so database cost stays flat.)*

## 6. How to run and team contributions

- **Run:** `python -m venv .venv` → activate → `pip install -r requirements.txt` → `python run.py` → scan the QR code on each phone (details: `README.md`).
- **Team:** S1 Mahmoud Nasralla: core server + reliable delivery · S2 Omar Sherif: protocols A and B · S3 Eyad Mohamed: registration, storage, groups · S4 Aly Waleed Mohamed Mostafa: UI, monitoring, evaluation, README, report.
