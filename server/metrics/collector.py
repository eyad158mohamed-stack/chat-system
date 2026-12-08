"""
server/metrics/collector.py
Owner: Student 4 (UI, Monitoring & Evaluation)

Collects live statistics about the server for the dashboard.
Other modules ONLY call the 6 functions at the bottom of this file
(the shared contract, Appendix B):
    connection_opened(protocol)   connection_closed(protocol)
    message_in(nbytes)            message_out(nbytes)
    processing_time(ms)           snapshot() -> dict
"""
import math
import time
from collections import deque

WINDOW_S = 5            # rates are measured over the last 5 seconds
LATENCY_SAMPLES = 200   # keep only the last 200 processing times


class MetricsCollector:
    def __init__(self, clock=time.monotonic):
        # clock is a function that returns "now" in seconds.
        # Tests pass a fake clock so they can jump forward in time.
        self.clock = clock
        self.started_at = clock()
        self.active = {"ws": 0, "sse": 0}   # open connections per protocol
        self.opened_total = 0               # connections ever opened
        self.closed_total = 0               # connections ever closed
        self.messages_total = 0             # messages handled by the router
        self.processing_ms_total = 0.0      # sum of all processing times (never drops)
        self.in_events = deque()            # (timestamp, nbytes) received
        self.out_events = deque()           # (timestamp, nbytes) sent
        self.proc_ms = deque(maxlen=LATENCY_SAMPLES)  # old samples drop off

    # ---- called by other modules -------------------------------------
    def connection_opened(self, protocol):
        self.active[protocol] = self.active.get(protocol, 0) + 1
        self.opened_total += 1

    def connection_closed(self, protocol):
        # max(0, ...) so a double close can never make the count negative
        self.active[protocol] = max(0, self.active.get(protocol, 0) - 1)
        self.closed_total += 1

    def message_in(self, nbytes):
        self.in_events.append((self.clock(), nbytes))

    def message_out(self, nbytes):
        self.out_events.append((self.clock(), nbytes))

    def processing_time(self, ms):
        self.proc_ms.append(ms)
        self.messages_total += 1
        self.processing_ms_total += ms

    # ---- helpers ------------------------------------------------------
    def _drop_old(self, events):
        """Remove events older than WINDOW_S seconds (oldest are on the left)."""
        cutoff = self.clock() - WINDOW_S
        while events and events[0][0] < cutoff:
            events.popleft()

    def _rates(self, events):
        """Return (messages per second, bytes per second) over the window."""
        self._drop_old(events)
        count = len(events)
        total_bytes = sum(nbytes for _, nbytes in events)
        return count / WINDOW_S, total_bytes / WINDOW_S

    def _p95(self):
        if not self.proc_ms:
            return 0.0
        ordered = sorted(self.proc_ms)
        index = math.ceil(0.95 * len(ordered)) - 1
        return ordered[index]

    # ---- read everything at once ---------------------------------------
    def snapshot(self):
        msgs_in, bytes_in = self._rates(self.in_events)
        msgs_out, bytes_out = self._rates(self.out_events)
        avg = sum(self.proc_ms) / len(self.proc_ms) if self.proc_ms else 0.0
        return {
            "active_connections": sum(self.active.values()),
            "by_protocol": dict(self.active),
            "msgs_in_per_s": round(msgs_in, 2),
            "msgs_out_per_s": round(msgs_out, 2),
            "bytes_in_per_s": round(bytes_in, 2),
            "bytes_out_per_s": round(bytes_out, 2),
            "avg_processing_ms": round(avg, 2),
            "p95_processing_ms": round(self._p95(), 2),
            "messages_total": self.messages_total,
            "processing_ms_total": round(self.processing_ms_total, 3),
            "connections_opened": self.opened_total,
            "connections_closed": self.closed_total,
            "uptime_s": int(self.clock() - self.started_at),
        }


# ---- The contract: one shared collector + 6 plain functions -------------
_collector = MetricsCollector()


def connection_opened(protocol):
    _collector.connection_opened(protocol)


def connection_closed(protocol):
    _collector.connection_closed(protocol)


def message_in(nbytes):
    _collector.message_in(nbytes)


def message_out(nbytes):
    _collector.message_out(nbytes)


def processing_time(ms):
    _collector.processing_time(ms)


def snapshot():
    return _collector.snapshot()