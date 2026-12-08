"""
benchmarks/phones_summary.py
Owner: Student 4 - Experiment 1, real-phone part (summary).

Each phone runs http://<laptop-ip>:8000/rtt.html, which saves its round-trip times
(send -> ack, 20 per protocol) to benchmarks/results/phones_rtt.csv.
This script turns that file into a table and a chart:
    python benchmarks/phones_summary.py
Output: benchmarks/results/phones_summary.csv, phones.png
"""
import csv
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import statistics
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def p95(values):
    ordered = sorted(values)
    return ordered[max(0, -(-95 * len(ordered) // 100) - 1)]


def main():
    source = RESULTS / "phones_rtt.csv"
    if not source.exists():
        raise SystemExit("No phone results yet: open /rtt.html on each phone first.")
    groups = defaultdict(list)                     # (protocol, device, distance) -> rtts
    with source.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            groups[(row["protocol"], row["device"], row["distance"])].append(float(row["rtt_ms"]))

    rows = []
    for (protocol, device, distance), rtts in sorted(groups.items()):
        rows.append({"protocol": protocol, "device": device, "distance": distance, "n": len(rtts),
                     "mean": round(statistics.mean(rtts), 2), "median": round(statistics.median(rtts), 2),
                     "p95": round(p95(rtts), 2)})
    for protocol in ("ws", "sse"):                 # one "all phones" row per protocol
        allr = [x for (p, _, _), r in groups.items() if p == protocol for x in r]
        if allr:
            rows.append({"protocol": protocol, "device": "ALL", "distance": "", "n": len(allr),
                         "mean": round(statistics.mean(allr), 2), "median": round(statistics.median(allr), 2),
                         "p95": round(p95(allr), 2)})

    out = RESULTS / "phones_summary.csv"
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("wrote", out)
    for r in rows:
        print(r)

    devices = sorted({r["device"] for r in rows if r["device"] != "ALL"})
    fig, ax = plt.subplots(figsize=(6, 3))
    w = 0.38
    for k, (protocol, label) in enumerate((("ws", "A: WebSocket"), ("sse", "B: HTTP + SSE"))):
        means = [next((r["mean"] for r in rows if r["device"] == d and r["protocol"] == protocol), 0)
                 for d in devices]
        ax.bar([i + (k - 0.5) * w for i in range(len(devices))], means, w, label=label)
    ax.set_xticks(range(len(devices)), devices, fontsize=8)
    ax.set_ylabel("round trip send -> ack (ms)")
    ax.set_title("Real phones on the hotspot (mean of 20)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS / "phones.png", dpi=150)
    print("wrote", RESULTS / "phones.png")


if __name__ == "__main__":
    main()
