"""
benchmarks/common.py
Owner: Student 4 (UI, Monitoring & Evaluation)

Shared helpers for the 3 experiments:
  - accounts:   get_token(), create_group()        (Student 3's REST API)
  - bots:       make_bot()                         (Student 2's bots.py)
  - timing:     Tracker (send time -> receive time, same clock as the server)
  - numbers:    stats() -> mean / median / p95
  - output:     write_csv(), server CPU sampling, /metrics snapshots

The bots run on the laptop with the server, so send and receive times come from
the same clock (time.perf_counter_ns) and one-way latency is exact.
"""
import asyncio
import csv
import math
import statistics
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import psutil

import bots  # Student 2's benchmarks/bots.py (WSBot, SSEBot)

RESULTS = Path(__file__).resolve().parent / "results"
RESULTS.mkdir(exist_ok=True)
PASSWORD = "bench_pass_123"            # test accounts only, used for benchmarks
TAG = "bench:"                         # every benchmark body starts with bench:<id>:


# ---- Accounts (Student 3: /api/register, /api/login, /api/groups) --------
def get_token(base_url, username):
    """Register the test user, or log in if it already exists. Returns the token."""
    creds = {"user": username, "pass": PASSWORD}          # Student 3's field names
    with httpx.Client(base_url=base_url, timeout=30) as http:
        r = http.post("/api/register", json=creds)
        if r.status_code not in (201, 409):     # 409 = created in an earlier run: fine
            r.raise_for_status()
        r = http.post("/api/login", json=creds)
        r.raise_for_status()
        return r.json()["token"]


def create_group(base_url, token, name, members):
    """Create a group (the creator is added by the server). Returns 'group:<id>'."""
    with httpx.Client(base_url=base_url, timeout=10) as http:
        r = http.post("/api/groups", json={"name": name, "members": members},
                      headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        return f"group:{r.json()['id']}"


# ---- Bots (Student 2) -----------------------------------------------------
# The ONLY place that depends on how Omar's bots.py is built:
#   WSBot / SSEBot(host "ip:port", user, token=None, backlog=False)
#   connect(), send(to, body) -> round-trip ms, close(); bytes_sent / bytes_recv
# The bots have no on_message hook, so we wrap their internal _on_event.
def make_bot(protocol, base_url, user, token, on_message):
    cls = bots.WSBot if protocol == "ws" else bots.SSEBot
    bot = cls(urlparse(base_url).netloc, user, token=token)
    original = bot._on_event

    def on_event(event, nbytes):
        original(event, nbytes)
        if event.get("type") == "msg":
            on_message(event)

    bot._on_event = on_event
    return bot


def wire_bytes(bot):
    """Bytes on the wire recorded by the bot (sent, received), or (None, None)."""
    return getattr(bot, "bytes_sent", None), getattr(bot, "bytes_recv", None)


# ---- Timing ---------------------------------------------------------------
def now_ms():
    return time.perf_counter_ns() / 1e6


def make_body(sample_id, size):
    """A body of exactly `size` characters that starts with bench:<id>:"""
    head = f"{TAG}{sample_id}:"
    return head + "x" * max(0, size - len(head))


def sample_id_of(msg):
    body = msg.get("body", "")
    if msg.get("type") != "msg" or not body.startswith(TAG):
        return None
    return body[len(TAG):].split(":", 1)[0]


class Tracker:
    """Remembers when each sample was sent and when each receiver got it."""

    def __init__(self):
        self.sent = {}                 # sample id -> send time (ms)
        self.received = {}             # sample id -> {receiver: time (ms)}
        self.waiters = {}              # sample id -> (receivers expected, Event)

    def on_message_for(self, receiver):
        def handler(msg):
            sid = sample_id_of(msg)
            if sid is None or msg.get("from") == receiver:
                return                 # not a benchmark message, or my own echo
            got = self.received.setdefault(sid, {})
            got.setdefault(receiver, now_ms())
            expected, event = self.waiters.get(sid, (None, None))
            if event is not None and len(got) >= expected:
                event.set()
        return handler

    def expect(self, sid, receivers):
        event = asyncio.Event()
        self.waiters[sid] = (receivers, event)
        return event

    def latency_to_last(self, sid):
        got = self.received.get(sid)
        if sid not in self.sent or not got:
            return None
        return max(got.values()) - self.sent[sid]


# ---- Numbers --------------------------------------------------------------
def p95(values):
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def stats(values):
    if not values:
        return {"n": 0, "mean": None, "median": None, "p95": None}
    return {
        "n": len(values),
        "mean": round(statistics.mean(values), 3),
        "median": round(statistics.median(values), 3),
        "p95": round(p95(values), 3),
    }


def write_csv(name, rows):
    path = RESULTS / name
    with path.open("w", newline="", encoding="utf-8") as f:
        fields = list(dict.fromkeys(k for row in rows for k in row))   # every column, in order
        writer = csv.DictWriter(f, fieldnames=fields, restval="")
        writer.writeheader()
        writer.writerows(rows)
    print("wrote", path)
    return path


# ---- Server side: CPU % and /metrics ------------------------------------
def server_process(port):
    """The process listening on the server port (for CPU %), or None."""
    try:
        for conn in psutil.net_connections(kind="tcp"):
            if conn.laddr and conn.laddr.port == port and conn.status == psutil.CONN_LISTEN and conn.pid:
                return psutil.Process(conn.pid)
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass
    return None


class CpuSampler:
    """Samples the server's CPU % once per second while a run is going."""

    def __init__(self, port):
        self.proc = server_process(port)
        self.samples = []
        self._task = None
        if self.proc is None:
            print("  note: server process not found, CPU % is for the whole laptop")

    def _read(self):
        return self.proc.cpu_percent(None) if self.proc else psutil.cpu_percent(None)

    async def _loop(self):
        self._read()                   # first call only starts the measurement
        while True:
            await asyncio.sleep(1)
            self.samples.append(self._read())

    def start(self):
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        return round(statistics.mean(self.samples), 1) if self.samples else None


def metrics_snapshot(base_url):
    with httpx.Client(base_url=base_url, timeout=10) as http:
        return http.get("/metrics").json()


def processing_avg_between(before, after):
    """Exact average server processing time (ms) of the messages between two snapshots."""
    count = after["messages_total"] - before["messages_total"]
    total = after.get("processing_ms_total", 0) - before.get("processing_ms_total", 0)
    return round(total / count, 3) if count else None


def setup_line(protocol_note, clients, size, distance):
    """The setup facts the TA asks for, printed and saved with every result."""
    import platform
    import sys
    return (f"laptop={platform.node()} cpu={platform.processor() or platform.machine()} "
            f"python={sys.version.split()[0]} protocol={protocol_note} clients={clients} "
            f"body={size}B distance={distance}")
