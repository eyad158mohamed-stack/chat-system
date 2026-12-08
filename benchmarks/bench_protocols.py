"""
benchmarks/bench_protocols.py
Owner: Student 4 - Experiment 1: Protocol comparison (A = WebSocket vs B = HTTP + SSE)

Setup: 2 bots, 100 messages each way, body 100 B, then 1 KB, both protocols.
Measures: one-way latency (mean / median / p95, ms) and bytes on the wire per message.

Run (server already running with `python run.py`, in another terminal):
    python benchmarks/bench_protocols.py --distance "laptop next to hotspot"
Output: benchmarks/results/protocols_samples.csv, protocols_summary.csv, protocols.png
"""
import argparse
import asyncio

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import common


async def run_one(base_url, protocol, size, count):
    tracker = common.Tracker()
    names = [f"bench_{protocol}_a", f"bench_{protocol}_b"]
    tokens = [common.get_token(base_url, n) for n in names]
    bot_a = common.make_bot(protocol, base_url, names[0], tokens[0], tracker.on_message_for(names[0]))
    bot_b = common.make_bot(protocol, base_url, names[1], tokens[1], tracker.on_message_for(names[1]))
    await bot_a.connect()
    await bot_b.connect()
    await asyncio.sleep(0.5)                       # let both connections settle

    samples = []
    pairs = [(bot_a, names[1], "a->b"), (bot_b, names[0], "b->a")]
    for sender, to, direction in pairs:
        sent_before, _ = common.wire_bytes(sender)
        for i in range(count):
            sid = f"{protocol}{size}{direction}{i}".replace("->", "")
            done = tracker.expect(sid, 1)
            tracker.sent[sid] = common.now_ms()
            await sender.send(to, common.make_body(sid, size))
            try:
                await asyncio.wait_for(done.wait(), timeout=5)
                latency = round(tracker.latency_to_last(sid), 3)
            except asyncio.TimeoutError:
                latency = None                     # lost or too slow: counted as missing
            samples.append({"protocol": protocol, "body_bytes": size, "direction": direction,
                            "i": i, "latency_ms": latency})
        sent_after, _ = common.wire_bytes(sender)
        if sent_before is not None and sent_after is not None:
            per_msg = round((sent_after - sent_before) / count, 1)
            for s in samples[-count:]:
                s["bytes_per_msg"] = per_msg
    await bot_a.close()
    await bot_b.close()
    return samples


def chart(summary, path):
    labels = [f"{r['protocol'].upper()} {r['body_bytes']}B" for r in summary]
    x = range(len(labels))
    fig, ax = plt.subplots(figsize=(6, 3))
    w = 0.27
    ax.bar([i - w for i in x], [r["mean"] or 0 for r in summary], w, label="mean")
    ax.bar(list(x), [r["median"] or 0 for r in summary], w, label="median")
    ax.bar([i + w for i in x], [r["p95"] or 0 for r in summary], w, label="p95")
    ax.set_xticks(list(x), labels)
    ax.set_ylabel("one-way latency (ms)")
    ax.set_title("Protocol A (WebSocket) vs B (HTTP + SSE)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    print("wrote", path)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--count", type=int, default=100, help="messages each way")
    ap.add_argument("--sizes", default="100,1024", help="body sizes in bytes")
    ap.add_argument("--distance", default="laptop and bots on the same machine")
    args = ap.parse_args()
    sizes = [int(s) for s in args.sizes.split(",")]

    all_samples, summary = [], []
    for protocol in ("ws", "sse"):
        for size in sizes:
            print(f"protocol={protocol} body={size}B ...")
            samples = await run_one(args.url, protocol, size, args.count)
            all_samples += samples
            lat = [s["latency_ms"] for s in samples if s["latency_ms"] is not None]
            row = {"protocol": protocol, "body_bytes": size, **common.stats(lat),
                   "lost": len(samples) - len(lat),
                   "bytes_per_msg": samples[0].get("bytes_per_msg"),
                   "setup": common.setup_line(protocol, 2, size, args.distance)}
            summary.append(row)
            print("  ", {k: row[k] for k in ("n", "mean", "median", "p95", "lost", "bytes_per_msg")})

    common.write_csv("protocols_samples.csv", all_samples)
    common.write_csv("protocols_summary.csv", summary)
    chart(summary, common.RESULTS / "protocols.png")


if __name__ == "__main__":
    asyncio.run(main())
