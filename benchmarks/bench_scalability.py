"""
benchmarks/bench_scalability.py
Owner: Student 4 - Experiment 2: Scalability

Setup: N = 2, 5, 10, 25, 50 bots; each sends 1 message/s for 30 s to a random peer; both protocols.
Measures: mean / p95 one-way latency, total throughput (messages delivered per second),
          server CPU % (psutil, sampled every second).

Run (server already running with `python run.py`, in another terminal):
    python benchmarks/bench_scalability.py --distance "laptop next to hotspot"
Quick try:  python benchmarks/bench_scalability.py --ns 2,5 --duration 5
Output: benchmarks/results/scalability.csv, scalability.png
"""
import argparse
import asyncio
import random
from urllib.parse import urlparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import common


async def run_one(base_url, protocol, n, duration):
    tracker = common.Tracker()
    names = [f"bench_s{protocol}_{i}" for i in range(n)]
    tokens = [common.get_token(base_url, name) for name in names]
    bots = [common.make_bot(protocol, base_url, name, t, tracker.on_message_for(name))
            for name, t in zip(names, tokens)]
    for bot in bots:
        await bot.connect()
    await asyncio.sleep(1)                         # let all connections settle

    cpu = common.CpuSampler(urlparse(base_url).port or 80)
    cpu.start()

    async def sender(index):
        await asyncio.sleep(random.random())       # spread the bots over the second
        for k in range(duration):
            to = random.choice([nm for j, nm in enumerate(names) if j != index])
            sid = f"s{protocol}{n}_{index}_{k}"
            tracker.expect(sid, 1)
            tracker.sent[sid] = common.now_ms()
            try:
                await bots[index].send(to, common.make_body(sid, 100))
            except Exception as err:               # a failed send counts as lost
                print("  send failed:", err)
            await asyncio.sleep(1)

    start = common.now_ms()
    await asyncio.gather(*(sender(i) for i in range(n)))
    await asyncio.sleep(2)                         # let the last messages arrive
    elapsed_s = (common.now_ms() - start) / 1000
    cpu_avg = await cpu.stop()
    for bot in bots:
        await bot.close()

    latencies = [l for sid in tracker.sent if (l := tracker.latency_to_last(sid)) is not None]
    return {
        "protocol": protocol, "clients": n, "sent": len(tracker.sent),
        "delivered": len(latencies), **common.stats(latencies),
        "throughput_msg_s": round(len(latencies) / elapsed_s, 2),
        "server_cpu_pct": cpu_avg,
    }


def chart(rows, path):
    fig, (left, right) = plt.subplots(1, 2, figsize=(8, 3))
    for protocol, label in (("ws", "A: WebSocket"), ("sse", "B: HTTP + SSE")):
        pts = [r for r in rows if r["protocol"] == protocol]
        ns = [r["clients"] for r in pts]
        left.plot(ns, [r["mean"] or 0 for r in pts], marker="o", label=f"{label} mean")
        left.plot(ns, [r["p95"] or 0 for r in pts], marker="x", linestyle="--", label=f"{label} p95")
        right.plot(ns, [r["server_cpu_pct"] or 0 for r in pts], marker="o", label=label)
    left.set_xlabel("clients (N)"); left.set_ylabel("latency (ms)"); left.set_title("Latency vs clients")
    right.set_xlabel("clients (N)"); right.set_ylabel("server CPU %"); right.set_title("CPU vs clients")
    left.set_ylim(bottom=0); right.set_ylim(bottom=0)
    left.legend(fontsize=7); right.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    print("wrote", path)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--ns", default="2,5,10,25,50", help="numbers of clients")
    ap.add_argument("--duration", type=int, default=30, help="seconds each bot sends for")
    ap.add_argument("--distance", default="laptop and bots on the same machine")
    args = ap.parse_args()

    rows = []
    for protocol in ("ws", "sse"):
        for n in [int(x) for x in args.ns.split(",")]:
            print(f"protocol={protocol} clients={n} ...")
            row = await run_one(args.url, protocol, n, args.duration)
            row["setup"] = common.setup_line(protocol, n, 100, args.distance)
            rows.append(row)
            print("  ", {k: row[k] for k in ("sent", "delivered", "mean", "p95",
                                             "throughput_msg_s", "server_cpu_pct")})

    common.write_csv("scalability.csv", rows)
    chart(rows, common.RESULTS / "scalability.png")


if __name__ == "__main__":
    asyncio.run(main())
