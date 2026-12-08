"""
tests/test_metrics.py
Owner: Student 4

Unit tests for server/metrics/collector.py.
Run from the project folder with:  python -m pytest -v
"""
from server.metrics import collector
from server.metrics.collector import MetricsCollector


class FakeClock:
    """A pretend clock. Tests move time forward by hand instead of waiting."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make():
    clock = FakeClock()
    return MetricsCollector(clock=clock), clock


def test_connections_open_and_close():
    m, _ = make()
    m.connection_opened("ws")
    m.connection_opened("ws")
    m.connection_opened("sse")
    m.connection_closed("ws")
    s = m.snapshot()
    assert s["active_connections"] == 2
    assert s["by_protocol"] == {"ws": 1, "sse": 1}
    assert s["connections_opened"] == 3
    assert s["connections_closed"] == 1


def test_count_never_goes_negative():
    m, _ = make()
    m.connection_closed("ws")          # close without an open
    assert m.snapshot()["by_protocol"]["ws"] == 0


def test_burst_raises_rate_then_falls_back():
    m, clock = make()
    for _ in range(20):                # burst of 20 messages, 100 bytes each
        m.message_in(100)
    s = m.snapshot()
    assert s["msgs_in_per_s"] == 4.0   # 20 messages / 5 s
    assert s["bytes_in_per_s"] == 400.0  # 2000 bytes / 5 s

    clock.advance(6)                   # 6 s later, the burst is outside the window
    s = m.snapshot()
    assert s["msgs_in_per_s"] == 0.0
    assert s["bytes_in_per_s"] == 0.0


def test_only_last_5_seconds_count():
    m, clock = make()
    m.message_out(50)                  # at t = 0
    clock.advance(3)
    m.message_out(50)                  # at t = 3
    clock.advance(3)                   # now t = 6: first one is too old
    assert m.snapshot()["msgs_out_per_s"] == 0.2   # 1 message / 5 s


def test_average_and_p95():
    m, _ = make()
    for ms in range(1, 101):           # samples 1, 2, ..., 100 ms
        m.processing_time(ms)
    s = m.snapshot()
    assert s["avg_processing_ms"] == 50.5
    assert s["p95_processing_ms"] == 95
    assert s["messages_total"] == 100


def test_keeps_only_last_200_samples():
    m, _ = make()
    for _ in range(300):
        m.processing_time(1000)        # old slow samples
    for _ in range(200):
        m.processing_time(1)           # 200 new fast samples push the old ones out
    assert m.snapshot()["avg_processing_ms"] == 1.0


def test_empty_snapshot_has_zeros():
    m, _ = make()
    s = m.snapshot()
    assert s["active_connections"] == 0
    assert s["avg_processing_ms"] == 0.0
    assert s["p95_processing_ms"] == 0.0


def test_contract_functions_exist():
    # The 6 functions other students call (Appendix B)
    for name in ["connection_opened", "connection_closed", "message_in",
                 "message_out", "processing_time", "snapshot"]:
        assert callable(getattr(collector, name))
    assert "active_connections" in collector.snapshot()

    

def test_metrics_route_returns_json():
    # Check GET /metrics on a tiny app that only has my routes
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server.metrics.routes import router

    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).get("/metrics")
    assert response.status_code == 200
    assert "active_connections" in response.json()
    assert "online_users" in response.json()

def test_processing_total_gives_exact_average_between_two_snapshots():
    # The benchmarks subtract two snapshots to get the average of one run only
    m, clock = make()
    for ms in (10, 10):
        m.processing_time(ms)
    before = m.snapshot()
    for ms in (1, 2, 3):
        m.processing_time(ms)
    after = m.snapshot()
    count = after["messages_total"] - before["messages_total"]
    total = after["processing_ms_total"] - before["processing_ms_total"]
    assert count == 3
    assert total / count == 2.0


def test_dashboard_qr_code_is_a_png():
    # The dashboard's "Scan to join" picture works even without docs/qr.png
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server.metrics.routes import router

    app = FastAPI()
    app.include_router(router)
    response = TestClient(app).get("/dashboard/qr.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
