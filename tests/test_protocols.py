"""Student 2 - Protocol A (WebSocket) and the POST side of Protocol B, tested against the
REAL server: Student 1's router, Student 3's login + SQLite + groups. (run: pytest -q)"""
import json

import pytest



def make_user(client, name, password="pass1234"):
    """Register + log in through Student 3's real API. Returns the token."""
    client.post("/api/register", json={"user": name, "pass": password})
    r = client.post("/api/login", json={"user": name, "pass": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]

SPECIAL = 'مرحبا "quoted" {braces} | pipe \\ backslash\nliteral \\n and \\t\ttab'


def msg(i, to, body="hello"):
    return json.dumps({"type": "msg", "id": "id-%06d" % i, "to": to, "body": body})


def recv_until(ws, kind):
    """Read frames until one of the given type arrives (pings may come in between)."""
    for _ in range(20):
        ev = json.loads(ws.receive_text())
        if ev["type"] == kind:
            return ev
    raise AssertionError("no %s frame" % kind)


def test_ws_rejects_bad_token(client):
    with pytest.raises(Exception):
        with client.websocket_connect("/ws?token=not-a-real-token"):
            pass


def test_ws_send_ack_and_deliver_exactly(client):
    ta, tb = make_user(client, "alice"), make_user(client, "bob")
    with client.websocket_connect("/ws?token=" + ta) as a, \
         client.websocket_connect("/ws?token=" + tb) as b:
        a.send_text(msg(1, "bob", SPECIAL))
        ack = recv_until(a, "ack")
        got = recv_until(b, "msg")
        assert ack["id"] == "id-000001" and ack["seq"] >= 1
        assert got["from"] == "alice" and got["seq"] == ack["seq"]
        assert got["body"] == SPECIAL                     # byte-for-byte identical


def test_ws_message_is_private(client):
    ta, tb, tc = (make_user(client, n) for n in ("alice", "bob", "carol"))
    with client.websocket_connect("/ws?token=" + ta) as a, \
         client.websocket_connect("/ws?token=" + tc) as c:
        a.send_text(msg(2, "bob"))
        recv_until(a, "ack")
        c.send_text('{"type":"sync","after":0}')          # carol asks for everything she may see
        c.send_text(msg(3, "alice", "marker"))            # then sends something herself
        ev = recv_until(c, "msg")
        assert ev["body"] == "marker"                     # bob's message never reached carol


def test_ws_bad_frame_gives_error_and_connection_survives(client):
    ta = make_user(client, "alice")
    with client.websocket_connect("/ws?token=" + ta) as a:
        a.send_text("{{{ not json")
        err = recv_until(a, "error")
        assert err["code"] == "bad_request"
        a.send_text(msg(4, "alice"))                      # still works afterwards
        assert recv_until(a, "ack")["id"] == "id-000004"


def test_ws_retry_same_id_is_not_stored_twice(client):
    ta = make_user(client, "alice")
    make_user(client, "bob")
    with client.websocket_connect("/ws?token=" + ta) as a:
        a.send_text(msg(5, "bob"))
        first = recv_until(a, "ack")
        a.send_text(msg(5, "bob"))                        # same id = a retry
        second = recv_until(a, "ack")
        assert first["seq"] == second["seq"]


def test_ws_sync_returns_missed_messages(client):
    ta, tb = make_user(client, "alice"), make_user(client, "bob")
    seqs = []
    with client.websocket_connect("/ws?token=" + ta) as a:
        for i in (11, 12, 13):
            a.send_text(msg(i, "bob"))
            seqs.append(recv_until(a, "ack")["seq"])
    with client.websocket_connect("/ws?token=" + tb) as b:  # bob was offline the whole time
        b.send_text('{"type":"sync","after":%d}' % seqs[0])
        got = [recv_until(b, "msg")["seq"] for _ in range(2)]
        assert got == seqs[1:]


def test_ws_not_a_group_member_is_refused_with_id(client):
    ta = make_user(client, "alice")
    tb = make_user(client, "bob")
    make_user(client, "carol")
    make_user(client, "dave")
    r = client.post("/api/groups", json={"name": "g", "members": ["carol", "dave"]},
                    headers={"Authorization": "Bearer " + tb})
    gid = r.json()["id"]                                  # alice is NOT in this group
    with client.websocket_connect("/ws?token=" + ta) as a:
        a.send_text(msg(20, "group:%d" % gid))
        err = recv_until(a, "error")
        assert err["code"] == "forbidden" and err["id"] == "id-000020"


def test_http_post_needs_token_and_returns_ack(client):
    ta = make_user(client, "alice")
    make_user(client, "bob")
    assert client.post("/api/messages", content=msg(30, "bob")).status_code == 401
    r = client.post("/api/messages", content=msg(30, "bob"),
                    headers={"Authorization": "Bearer " + ta})
    assert r.status_code == 200 and r.json()["type"] == "ack"


def test_http_bad_body_is_400_with_message_id(client):
    ta = make_user(client, "alice")
    r = client.post("/api/messages", headers={"Authorization": "Bearer " + ta},
                    content='{"type":"msg","id":"abcdefgh","to":"b!","body":"x"}')
    assert r.status_code == 400
    assert r.json()["code"] == "bad_request" and r.json()["id"] == "abcdefgh"


def test_http_not_a_group_member_is_403_with_id(client):
    ta, tb = make_user(client, "alice"), make_user(client, "bob")
    make_user(client, "carol")
    make_user(client, "dave")
    gid = client.post("/api/groups", json={"name": "g", "members": ["carol", "dave"]},
                      headers={"Authorization": "Bearer " + tb}).json()["id"]
    r = client.post("/api/messages", content=msg(31, "group:%d" % gid),
                    headers={"Authorization": "Bearer " + ta})
    assert r.status_code == 403 and r.json()["id"] == "id-000031"


def test_stream_rejects_bad_token(client):
    assert client.get("/api/stream?token=bad").status_code == 401


def test_bug_in_another_module_does_not_drop_the_connection(client, monkeypatch):
    """If S1/S3 code throws, the phone gets an error but stays connected."""
    from server.protocols import deps
    ta = make_user(client, "alice")

    async def broken(user, env):
        raise RuntimeError("bug in router or DB")
    monkeypatch.setattr(deps.core, "handle_message", broken)
    with client.websocket_connect("/ws?token=" + ta) as a:
        a.send_text(msg(40, "bob"))
        err = recv_until(a, "error")
        assert err["code"] == "server_error" and "id" not in err   # no id -> client retries
        a.send_text('{"type":"pong"}')                              # connection still alive
    r = client.post("/api/messages", content=msg(41, "bob"),
                    headers={"Authorization": "Bearer " + ta})
    assert r.status_code == 500 and r.json()["code"] == "server_error"
