"""Student 2 - unit tests for envelope.py (run: pytest -q)"""
import json
import pytest
from server.protocols import envelope
from server.protocols.envelope import EnvelopeError

NASTY = [
    'مرحبا "quoted" \'single\' {braces} [brackets] | pipe \\ backslash',
    "literal \\n and \\t typed as text",          # the characters \ n and \ t
    "line one\nline two\n\tindented after a real tab",
    "emoji \U0001F600 <b>not bold</b> <script>alert(1)</script>",
    "  leading and trailing spaces  ",
    "\u2028 line separator and \r carriage return",
]


def make(body):
    return {"type": "msg", "id": "abcdefgh-1234", "to": "bob", "body": body}


@pytest.mark.parametrize("body", NASTY)
def test_round_trip_is_exact(body):
    wire = envelope.encode(make(body))
    assert "\n" not in wire and "\r" not in wire     # always ONE line (needed for SSE)
    assert envelope.decode(wire)["body"] == body      # byte-for-byte identical


def test_arabic_is_not_escaped():
    assert "مرحبا" in envelope.encode(make("مرحبا"))


def test_group_and_user_targets():
    for to in ("bob", "Alice_99", "omar.sherif", "a-b", "x", "group:7"):
        d = dict(make("hi"), to=to)
        assert envelope.decode(json.dumps(d))["to"] == to


@pytest.mark.parametrize("raw", [
    "not json", "[]", "123", '{"type":"nope"}',
    '{"type":"msg"}',
    '{"type":"msg","id":"short","to":"bob","body":"x"}',
    '{"type":"msg","id":"abcdefgh","to":"b!","body":"x"}',
    '{"type":"msg","id":"abcdefgh","to":"bob","body":""}',
    '{"type":"msg","id":"abcdefgh","to":"bob","body":"   "}',
    '{"type":"msg","id":"abcdefgh","to":"bob","body":123}',
    '{"type":"msg","id":"abcdefgh","to":"group:0","body":"x"}',
    '{"type":"msg","id":"abcdefgh","to":"group:abc","body":"x"}',
    '{"type":"sync","after":-1}', '{"type":"sync","after":"3"}', '{"type":"sync","after":true}',
])
def test_bad_input_raises(raw):
    with pytest.raises(EnvelopeError):
        envelope.decode(raw)


def test_too_big():
    with pytest.raises(EnvelopeError):
        envelope.decode(envelope.encode(make("x" * 4001)))
    with pytest.raises(EnvelopeError):
        envelope.decode("x" * (16 * 1024 + 1))


def test_client_cannot_fake_sender():
    d = dict(make("hi"), **{"from": "admin", "seq": 99})
    out = envelope.decode(json.dumps(d))
    assert "from" not in out and "seq" not in out


def test_error_carries_message_id():
    with pytest.raises(EnvelopeError) as e:
        envelope.decode('{"type":"msg","id":"abcdefgh","to":"b!","body":"x"}')
    assert e.value.msg_id == "abcdefgh"


def test_sync_default():
    assert envelope.decode('{"type":"sync"}')["after"] == 0


def test_pong_is_accepted():
    assert envelope.decode('{"type":"pong"}') == {"type": "pong"}
