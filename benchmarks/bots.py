"""bots.py - Owner: Student 2.  Python bot clients for BOTH protocols (used for benchmarks, and handed to S4).

Both bots have the same methods:  await bot.connect() / await bot.send(to, body) -> rtt_ms / await bot.close()
Both record:  bot.received (list of msgs), bot.latencies_ms (one-way, sender->receiver, same laptop clock),
              bot.bytes_sent / bot.bytes_recv  (APPROXIMATE bytes on the wire, headers included).
Run a quick comparison:  python benchmarks/bots.py --host 127.0.0.1:8000 --n 100 --size 100
"""
import argparse
import asyncio
import json
import statistics
import time
import uuid

import httpx
import websockets

SENT_AT = {}          # msg id -> perf_counter_ns when it was sent (shared by all bots in this process)


def new_id():
    return uuid.uuid4().hex


def login(host, user, password="bench-pass-1"):
    """Register (ignored if the user exists) and log in. Returns the token."""
    with httpx.Client(base_url="http://" + host) as c:
        c.post("/api/register", json={"user": user, "pass": password})
        r = c.post("/api/login", json={"user": user, "pass": password})
        r.raise_for_status()
        return r.json()["token"]


class BaseBot:
    def __init__(self, host, user, token=None, backlog=False):
        self.host, self.user, self.backlog = host, user, backlog     # backlog=False: ignore old messages
        self.token = token or login(host, user)      # real login through Student 3's API
        self.received, self.latencies_ms = [], []
        self.bytes_sent = self.bytes_recv = 0
        self._acks = {}                              # id -> Future
        self._tasks = []

    def _on_event(self, ev, nbytes):
        self.bytes_recv += nbytes
        if ev.get("type") == "ack":
            fut = self._acks.pop(ev["id"], None)
            if fut and not fut.done():
                fut.set_result(ev)
        elif ev.get("type") == "msg":
            self.received.append(ev)
            t0 = SENT_AT.get(ev["id"])
            if t0 and ev.get("from") != self.user:   # one-way latency only for messages from OTHER bots
                self.latencies_ms.append((time.perf_counter_ns() - t0) / 1e6)

    def _envelope(self, to, body):
        env = {"type": "msg", "id": new_id(), "to": to, "body": body}
        SENT_AT[env["id"]] = time.perf_counter_ns()
        return env

    def summary(self):
        lat = sorted(self.latencies_ms)
        if not lat:
            return {}
        return {"n": len(lat), "mean_ms": round(statistics.mean(lat), 3),
                "median_ms": round(statistics.median(lat), 3),
                "p95_ms": round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 3)}


class WSBot(BaseBot):
    protocol = "ws"

    async def connect(self):
        self.ws = await websockets.connect("ws://%s/ws?token=%s" % (self.host, self.token),
                                           max_size=None)
        self._tasks.append(asyncio.create_task(self._reader()))
        if self.backlog:
            await self._raw({"type": "sync", "after": 0})

    async def _raw(self, obj):
        text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        n = len(text.encode("utf-8"))
        self.bytes_sent += n + 6 + (2 if n > 125 else 0)       # frame header (2) + mask (4) [+ ext. length]
        await self.ws.send(text)

    async def _reader(self):
        try:
            async for raw in self.ws:
                n = len(raw.encode("utf-8"))
                ev = json.loads(raw)
                if ev.get("type") == "ping":                 # answer like ws.js, or the server drops us
                    await self.ws.send('{"type":"pong"}')
                    continue
                self._on_event(ev, n + 2 + (2 if n > 125 else 0))   # server frames: no mask
        except Exception:
            pass

    async def send(self, to, body):
        env = self._envelope(to, body)
        fut = asyncio.get_running_loop().create_future()
        self._acks[env["id"]] = fut
        t0 = time.perf_counter_ns()
        await self._raw(env)
        await asyncio.wait_for(fut, 10)
        return (time.perf_counter_ns() - t0) / 1e6             # round-trip send -> ack

    async def close(self):
        for t in self._tasks:
            t.cancel()
        await self.ws.close()


class SSEBot(BaseBot):
    protocol = "sse"

    async def connect(self):
        self.http = httpx.AsyncClient(base_url="http://" + self.host, timeout=None)
        self.sid = None
        started = asyncio.get_running_loop().create_future()
        self._tasks.append(asyncio.create_task(self._reader(started)))
        await asyncio.wait_for(started, 10)

    async def _reader(self, started):
        event, data = None, []
        try:
            async with self.http.stream("GET", "/api/stream", params={"token": self.token, "after": 0 if self.backlog else 10 ** 9}) as r:
                async for line in r.aiter_lines():
                    self.bytes_recv += len(line.encode("utf-8")) + 1
                    if line.startswith("event:"):
                        event = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].lstrip())
                    elif line == "":                            # blank line ends one event
                        if data:
                            ev = json.loads("\n".join(data))
                            if event == "hello":
                                self.sid = ev["sid"]
                                self._tasks.append(asyncio.create_task(self._heartbeat()))
                                if not started.done():
                                    started.set_result(True)
                            else:
                                self._on_event(ev, 0)
                        event, data = None, []
        except Exception:
            if not started.done():
                started.set_exception(RuntimeError("stream failed"))

    async def _heartbeat(self):
        """Like sse.js: tell the server every 3 s that this stream is alive."""
        while True:
            await asyncio.sleep(3)
            try:
                await self.http.post("/api/heartbeat", params={"sid": self.sid},
                                     headers={"Authorization": "Bearer " + self.token})
            except Exception:
                pass

    async def send(self, to, body):
        env = self._envelope(to, body)
        payload = json.dumps(env, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        req = self.http.build_request("POST", "/api/messages", content=payload,
                                      headers={"Authorization": "Bearer " + self.token,
                                               "Content-Type": "application/json"})
        head = len(("POST /api/messages HTTP/1.1\r\n").encode()) + 2 + sum(len(k) + len(v) + 4 for k, v in req.headers.raw)
        self.bytes_sent += head + len(payload)                 # approx: request line + headers + body
        t0 = time.perf_counter_ns()
        resp = await self.http.send(req)
        self.bytes_recv += 120 + len(resp.content)              # approx: status line + headers + body
        resp.raise_for_status()
        return (time.perf_counter_ns() - t0) / 1e6             # round-trip send -> ack (HTTP response)

    async def close(self):
        for t in self._tasks:
            t.cancel()
        await self.http.aclose()


async def compare(host, n, size):
    """bench_a sends n messages to bench_b, one after the other. Returns stats per protocol."""
    out = {}
    for cls in (WSBot, SSEBot):
        a, b = cls(host, "bench_a"), cls(host, "bench_b")
        await a.connect(); await b.connect()
        await asyncio.sleep(0.3)
        for bot in (a, b):                                      # do not count connection set-up bytes
            bot.bytes_sent = bot.bytes_recv = 0
        rtts = [await a.send("bench_b", "x" * size) for _ in range(n)]
        await asyncio.sleep(0.5)
        rtts.sort()
        out[cls.protocol] = {
            "rtt_mean_ms": round(statistics.mean(rtts), 2),
            "rtt_p95_ms": round(rtts[int(len(rtts) * 0.95) - 1], 2),
            "oneway_mean_ms": b.summary().get("mean_ms"),
            "received": len(b.received), "of": n,
            "bytes_sent_per_msg": round(a.bytes_sent / n),
            "bytes_recv_per_msg_receiver": round(b.bytes_recv / max(1, len(b.received))),
        }
        await a.close(); await b.close()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1:8000")
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--size", type=int, default=100, help="body size in characters")
    args = ap.parse_args()
    res = asyncio.run(compare(args.host, args.n, args.size))
    print("n=%d messages, body=%d chars, host=%s" % (args.n, args.size, args.host))
    print("%-5s %-12s %-12s %-14s %-9s %-14s %-14s" % ("proto", "rtt_mean_ms", "rtt_p95_ms", "oneway_mean_ms", "received", "B_sent/msg", "B_recv/msg"))
    for p, r in res.items():
        print("%-5s %-12s %-12s %-14s %-9s %-14s %-14s" % (p, r["rtt_mean_ms"], r["rtt_p95_ms"], r["oneway_mean_ms"],
              "%d/%d" % (r["received"], r["of"]), r["bytes_sent_per_msg"], r["bytes_recv_per_msg_receiver"]))
