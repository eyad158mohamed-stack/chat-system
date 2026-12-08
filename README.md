# Real-Time Client-Server Messaging System

CSEN 503 (Winter 2026), GUC. A chat app that runs on a laptop server and is used from phones on the same Wi-Fi.

- **Two protocols**, switchable in the app:
  - **Protocol A:** WebSocket + JSON (`/ws`)
  - **Protocol B:** HTTP POST (`/api/messages`) + Server-Sent Events (`/api/stream`)
- **Reliable delivery:** every message gets an ack; unacked messages are resent after reconnecting; no duplicates.
- **Additional features:** user registration with stored history (SQLite) and group chat.
- **Monitoring:** a live server dashboard at `/dashboard` (connections, message rates, processing time).

![Architecture](docs/architecture.svg)

---

## 1. Requirements

- **Python 3.11 or newer** (tested with 3.12). Check with `python --version`.
- A laptop and phones on the **same Wi-Fi network** (a phone hotspot works too).
- No Node.js or build step: the client is plain HTML/CSS/JavaScript.

## 2. Install (one time)

```bash
git clone https://github.com/eyad158mohamed-stack/chat-system.git
cd chat-system
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
python -m pip install -r requirements.txt
```

- Activate the virtual environment (`.venv`) again in every new terminal before running the server.

## 3. Run the server

```bash
python run.py
```

- The terminal prints the address for the phones (for example `http://192.168.1.20:8000`) and a **QR code**.
- The server listens on **port 8000** on all network interfaces (`0.0.0.0`).
- Stop it with **Ctrl+C** (press twice if a browser tab is still connected).

### Windows firewall (first run only)

- Windows asks whether Python may use the network: tick **Private networks** and click **Allow**.
- If the phones still cannot connect: Windows Security → Firewall & network protection → Allow an app through firewall → make sure **Python** is ticked for **Private**.
- The Wi-Fi network on the laptop must be set to **Private**, not Public.

## 4. Use it on the phones

1. Scan the QR code (or type the address) on each phone.
2. **Register** a username and password, then log in.
3. Tap a person to chat one-to-one, or **+ New group** to create a group (3 people or more).
4. **Switch protocol:** tap ⚙ (Settings) → choose **WebSocket** or **HTTP + SSE**. The page reconnects; you stay logged in and keep your history.

## 5. Live dashboard (monitoring)

Open on the laptop: **http://localhost:8000/dashboard**

| Shows | Meaning |
|---|---|
| Active connections | phones connected now, split by WebSocket / SSE |
| Messages in/s, out/s | message rate over the last 5 seconds (and bytes/s) |
| Processing time | average and p95 time the server needs per message (ms) |
| Totals, uptime | messages handled, connections opened/closed |
| Online users | who is connected now |

- Updates every second by itself. The raw numbers are at `/metrics` (JSON).

## 6. Run the tests

```bash
python -m pytest -q
```

- All tests must pass before merging into `main`.
- The browser reliability test needs Node.js (optional): `node tests/reliability.test.js`

## 7. Performance evaluation

Start the server first (`python run.py`), then in a **second terminal** (with `.venv` activated):

```bash
python benchmarks/bench_protocols.py     # 1. WebSocket vs HTTP+SSE: latency + bytes per message
python benchmarks/bench_scalability.py   # 2. 2-50 bot clients: latency, throughput, server CPU %
python benchmarks/bench_groups.py        # 3. group (3-25 members) vs one-to-one: latency + server time
```

- Each script writes a CSV table and a PNG chart to `benchmarks/results/`.
- The bots (`benchmarks/bots.py`) run on the laptop, so they share the server's clock and one-way latency is exact.
- Add `--distance "phone 1 m from hotspot"` (or similar) to record the setup; `--help` lists all options.
- **Real phones (round-trip time):** on each phone open `http://<laptop-ip>:8000/rtt.html`, type a phone name and the distance from the hotspot, tap **Run test** (20 messages per protocol). Then on the laptop: `python benchmarks/phones_summary.py` → `phones_summary.csv` + `phones.png`.
- Close other heavy programs while measuring.

## 8. Project layout

```
chat-system/
├── run.py                  start the server (prints address + QR code)
├── requirements.txt        Python packages
├── server/
│   ├── app.py              FastAPI app: mounts every router + serves client/
│   ├── config.py           host, port, ping/timeout and queue settings
│   ├── core/               Student 1: router (ack after commit), sessions, heartbeat
│   ├── protocols/          Student 2: ws_protocol.py (A), http_sse_protocol.py (B), envelope.py, PROTOCOLS.md
│   ├── features/           Student 3: auth.py (register/login/users), groups.py
│   ├── storage/            Student 3: SQLite layer (schema.sql, db.py)
│   └── metrics/            Student 4: live metrics (collector.py) + /metrics, /dashboard (routes.py)
├── client/
│   ├── index.html          the phone app
│   ├── css/style.css
│   ├── js/app.js           screens, chat logs, groups, settings (Student 4)
│   ├── js/reliability.js   outbox, resend, de-dup (Student 1)
│   ├── js/account.js       register/login/users/groups API client (Student 3)
│   ├── js/transport/       ws.js (A), sse.js (B), index.js (Student 2)
│   ├── dashboard.html      the live dashboard
│   ├── rtt.html            phone round-trip test
│   └── protocol-test.html  manual protocol tester
├── benchmarks/             3 performance experiments + bots.py; results/ = CSV + PNG
├── docs/                   design.pdf (report), design.md (its source), architecture.svg
├── tests/                  pytest tests (+ reliability.test.js, run with Node)
└── data/                   chat.db is created here when the server runs (not in Git)
```

## 9. Documents

- Design report: [docs/design.pdf](docs/design.pdf) (source: `docs/design.md`; rebuild with `python docs/build_pdf.py`)
- Protocol specification: [server/protocols/PROTOCOLS.md](server/protocols/PROTOCOLS.md)

## 10. Team

| Student | Name | Part |
|---|---|---|
| 1 | Mahmoud Nasralla | Server core, routing and reliability |
| 2 | Omar Sherif | Protocol A (WebSocket) and Protocol B (HTTP + SSE) |
| 3 | Eyad Mohamed | Accounts, storage (SQLite) and groups |
| 4 | Aly Waleed Mohamed Mostafa | UI, monitoring and performance evaluation |
