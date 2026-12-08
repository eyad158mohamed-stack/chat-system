"""
benchmarks/bench_groups.py
Owner: Student 4 - Experiment 3: Additional feature, group chat vs one-to-one

Setup: group size 2 (= one-to-one message), 3, 10, 25 members; 100 messages each; Protocol A.
Measures: latency until the LAST member receives the message (mean / p95, ms), and the
          server's processing time per message (from /metrics, exact for this run).

Run (server already running with `python run.py`, in another terminal):
    python benchmarks/bench_groups.py --distance "laptop next to hotspot"
Output: benchmarks/results/groups.csv, groups.png
"""
import argparse
import asyncio

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import common


async def run_one(base_url, size, count, protocol):
    tracker = common.Tracker()
    names = [f"bench_g{size}_{i}" for i in range(size)]
    tokens = [common.get_token(base_url, name) for name in names]
    if size == 2:
        to = names[1]                              # one-to-one: no group needed
    else:                                          # the sender creates the group
        to = common.create_group(base_url, tokens[0], f"bench{size}", names[1:])
    bots = [common.make_bot(protocol, base_url, name, t, tracker.on_message_for(name))
            for name, t in zip(names, tokens)]
    for bot in bots:
        await bot.connect()
    await asyncio.sleep(1)

    before = common.metrics_snapshot(base_url)
    latencies, lost = [], 0
    for i in range(count):
        sid = f"g{size}_{i}"
        done = tracker.expect(sid, size - 1)       # every member except the sender
        tracker.sent[sid] = common.now_ms()
        await bots[0].send(to, common.make_body(sid, 100))
        try:
            await asyncio.wait_for(done.wait(), timeout=5)
            latencies.append(tracker.latency_to_last(sid))
        except asyncio.TimeoutError:
            lost += 1
    after = common.metrics_snapshot(base_url)
    for bot in bots:
        await bot.close()

    return {"members": size, "kind": "one-to-one" if size == 2 else "group",
            **common.stats(latencies), "lost": lost,
            "server_processing_ms": common.processing_avg_between(before, after)}


def chart(rows, path):
    fig, (left, right) = plt.subplots(1, 2, figsize=(8, 3))
    sizes = [r["members"] for r in rows]
    left.plot(sizes, [r["mean"] or 0 for r in rows], marker="o", label="mean")
    left.plot(sizes, [r["p95"] or 0 for r in rows], marker="x", linestyle="--", label="p95")
    left.set_xlabel("members (2 = one-to-one)"); left.set_ylabel("latency to last member (ms)")
    left.set_title("Delivery latency"); left.legend(fontsize=7)
    right.bar([str(s) for s in sizes], [r["server_processing_ms"] or 0 for r in rows])
    right.set_xlabel("members"); right.set_ylabel("server processing (ms)")
    right.set_title("Server time per message")
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    print("wrote", path)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--sizes", default="2,3,10,25", help="members per chat")
    ap.add_argument("--count", type=int, default=100, help="messages per size")
    ap.add_argument("--protocol", default="ws", choices=["ws", "sse"])
    ap.add_argument("--distance", default="laptop and bots on the same machine")
    args = ap.parse_args()

    rows = []
    for size in [int(s) for s in args.sizes.split(",")]:
        print(f"members={size} ...")
        row = await run_one(args.url, size, args.count, args.protocol)
        row["setup"] = common.setup_line(args.protocol, size, 100, args.distance)
        rows.append(row)
        print("  ", {k: row[k] for k in ("n", "mean", "p95", "lost", "server_processing_ms")})

    common.write_csv("groups.csv", rows)
    chart(rows, common.RESULTS / "groups.png")


if __name__ == "__main__":
    asyncio.run(main())
