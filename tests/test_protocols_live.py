"""Student 2 - LIVE tests: a real uvicorn server on a free port, real sockets.
Covers what TestClient cannot: the SSE stream, resume with Last-Event-ID, and the
heartbeat (a silent phone must stay connected, a dead phone must be dropped).
These take ~40 s because they wait for the heartbeat on purpose."""
import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
import websockets

from server import config
from server.core import connection_manager

SPECIAL = 'مرحبا "quoted" {braces} | pipe \\ backslash\nliteral \\n and \\t\ttab'


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    from server.storage import db
    old_defaults = db.init_db.__defaults__
    old_dead, old_ping = config.DEAD_AFTER, config.PING_INTERVAL
    db.init_db.__defaults__ = (tmp_path_factory.mktemp("db") / "live.db",)
    config.DEAD_AFTER, config.PING_INTERVAL = 3, 1      # fast heartbeat for testing
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config("server.app:app", host="127.0.0.1", port=port,
                                        log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    yield "127.0.0.1:%d" % port
    srv.should_exit = True
    t.join(5)
    db.init_db.__defaults__ = old_defaults
    config.DEAD_AFTER, config.PING_INTERVAL = old_dead, old_ping


def login(host, name):
    with httpx.Client(base_url="http://" + host) as c:
        c.post("/api/register", json={"user": name, "pass": "pass1234"})
        return c.post("/api/login", json={"user": name, "pass": "pass1234"}).json()["token"]


async def sse_events(host, token, out, headers=None, after=0, heartbeat=False, stop=None):
    """Read an SSE stream into `out` as (event_name, data_dict, id_line)."""
    async with httpx.AsyncClient(base_url="http://" + host, timeout=None) as c:
        async with c.stream("GET", "/api/stream", params={"token": token, "after": after},
                            headers=headers or {}) as r:
            name, data, eid, hb = None, None, None, None
            async for line in r.aiter_lines():
                if line.startswith("event:"):
                    name = line[6:].strip()
                elif line.startswith("data:"):
                    data = json.loads(line[5:].strip())
                elif line.startswith("id:"):
                    eid = line[3:].strip()
                elif line == "" and data is not None:
                    out.append((name, data, eid))
                    if heartbeat and name == "hello":
                        sid = data["sid"]

                        async def beat():
                            while True:
                                await c.post("/api/heartbeat", params={"sid": sid},
                                             headers={"Authorization": "Bearer " + token})
                                await asyncio.sleep(1)
                        hb = asyncio.create_task(beat())
                    name, data, eid = None, None, None
                if stop and stop.is_set():
                    break
            if hb:
                hb.cancel()


def test_ws_to_sse_exact_text_and_event_id(server):
    ta, tb = login(server, "alice"), login(server, "bob")

    async def run():
        got = []
        reader = asyncio.create_task(sse_events(server, tb, got, after=10 ** 9))
        await asyncio.sleep(0.5)
        async with websockets.connect("ws://%s/ws?token=%s" % (server, ta)) as a:
            await a.send(json.dumps({"type": "msg", "id": "live-0001", "to": "bob", "body": SPECIAL}))
            for _ in range(10):
                ev = json.loads(await a.recv())
                if ev["type"] == "ack":
                    break
        for _ in range(40):
            if any(n == "msg" for n, _, _ in got):
                break
            await asyncio.sleep(0.1)
        reader.cancel()
        return ev, got

    ack, got = asyncio.run(run())
    msgs = [(d, eid) for n, d, eid in got if n == "msg"]
    assert msgs, got
    data, eid = msgs[0]
    assert data["body"] == SPECIAL and data["from"] == "alice"
    assert eid == str(ack["seq"])                          # id: line = seq (for Last-Event-ID)
    assert got[0][0] == "hello"                            # first event gives the session id


def test_sse_resume_with_last_event_id(server):
    ta, tb = login(server, "alice2"), login(server, "bob2")
    seqs = []
    with httpx.Client(base_url="http://" + server) as c:
        for i in range(3):
            r = c.post("/api/messages", headers={"Authorization": "Bearer " + ta},
                       content=json.dumps({"type": "msg", "id": "resume-%04d" % i,
                                           "to": "bob2", "body": str(i)}))
            seqs.append(r.json()["seq"])

    async def run():
        got = []
        t = asyncio.create_task(sse_events(server, tb, got, after=0,
                                           headers={"Last-Event-ID": str(seqs[0])}))
        await asyncio.sleep(1.0)
        t.cancel()
        return got

    got = asyncio.run(run())
    assert [d["seq"] for n, d, _ in got if n == "msg"] == seqs[1:]   # header beat ?after=0


def count_for(user):
    return len(connection_manager.sessions_for(user))


def test_silent_ws_phone_that_answers_pings_stays_connected(server):
    """The TA leaves phone A open without sending anything: it must NOT be dropped."""
    ta = login(server, "quiet")

    async def run():
        async with websockets.connect("ws://%s/ws?token=%s" % (server, ta)) as a:
            end = time.monotonic() + 8                     # much longer than DEAD_AFTER=3
            while time.monotonic() < end:
                try:
                    ev = json.loads(await asyncio.wait_for(a.recv(), 1))
                except asyncio.TimeoutError:
                    continue
                if ev["type"] == "ping":
                    await a.send('{"type":"pong"}')        # what ws.js does automatically
            still = count_for("quiet")
            await a.send(json.dumps({"type": "msg", "id": "quiet-0001", "to": "quiet", "body": "hi"}))
            while True:
                ev = json.loads(await asyncio.wait_for(a.recv(), 3))
                if ev["type"] == "ack":
                    return still

    assert asyncio.run(run()) == 1


def test_dead_ws_phone_is_dropped_by_the_heartbeat(server):
    """Airplane mode: the phone stops answering. The server must drop it within seconds."""
    ta = login(server, "ghost")

    async def run():
        a = await websockets.connect("ws://%s/ws?token=%s" % (server, ta))
        await asyncio.sleep(0.3)
        before = count_for("ghost")
        await asyncio.sleep(7)                             # never answers a ping
        after = count_for("ghost")
        await a.close()
        return before, after

    assert asyncio.run(run()) == (1, 0)


def test_sse_heartbeat_keeps_stream_alive_and_missing_heartbeat_drops_it(server):
    t1, t2 = login(server, "beating"), login(server, "silent")

    async def run():
        alive, dead = [], []
        a = asyncio.create_task(sse_events(server, t1, alive, after=10 ** 9, heartbeat=True))
        b = asyncio.create_task(sse_events(server, t2, dead, after=10 ** 9, heartbeat=False))
        await asyncio.sleep(0.5)
        before = (count_for("beating"), count_for("silent"))
        await asyncio.sleep(7)
        after = (count_for("beating"), count_for("silent"))
        a.cancel()
        b.cancel()
        return before, after

    before, after = asyncio.run(run())
    assert before == (1, 1)
    assert after == (1, 0)
