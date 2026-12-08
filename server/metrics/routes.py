"""
server/metrics/routes.py
Owner: Student 4 (UI, Monitoring & Evaluation)

Web addresses for monitoring. Student 1's server/app.py adds them with:
    app.include_router(metrics_routes.router)

    GET /metrics            -> one JSON snapshot (handy for the report)
    GET /metrics/stream     -> Server-Sent Events: one snapshot every second
    GET /dashboard          -> the live dashboard page (client/dashboard.html)
    POST /metrics/rtt       -> saves one phone's round-trip times (client/rtt.html)
    GET /dashboard/qr.png   -> QR code of the phone address (docs/qr.png if it exists,
                               otherwise made on the fly from the laptop's LAN IP)
"""
import asyncio
import csv
import io
import time
import json
import socket
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from server.metrics import collector

# Student 1's connection manager knows WHICH users are online.
# Until Student 1's code exists, this import fails and we skip that part.
try:
    from server.core import connection_manager
except ImportError:
    connection_manager = None

PROJECT_ROOT = Path(__file__).resolve().parents[2]   # .../chat-system
DASHBOARD_FILE = PROJECT_ROOT / "client" / "dashboard.html"
QR_FILE = PROJECT_ROOT / "docs" / "qr.png"
RTT_FILE = PROJECT_ROOT / "benchmarks" / "results" / "phones_rtt.csv"

router = APIRouter()


def full_snapshot():
    """Collector numbers + the list of online users (if S1's code is there)."""
    snap = collector.snapshot()
    online = []
    if connection_manager is not None and hasattr(connection_manager, "online_users"):
        online = sorted(connection_manager.online_users())
    snap["online_users"] = online
    return snap


@router.get("/metrics")
def metrics_json():
    return full_snapshot()


@router.get("/metrics/stream")
async def metrics_stream(request: Request):
    async def events():
        while True:
            if await request.is_disconnected():   # dashboard tab was closed
                break
            # SSE format: "data: <one line of JSON>" followed by a blank line
            yield f"data: {json.dumps(full_snapshot())}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/metrics/rtt")
async def save_phone_rtt(request: Request):
    """Experiment 1, phone part: append one phone's samples to phones_rtt.csv."""
    data = await request.json()
    samples = [float(x) for x in data.get("samples", [])][:1000]
    protocol = "sse" if data.get("protocol") == "sse" else "ws"
    device = str(data.get("device", "phone"))[:40]
    distance = str(data.get("distance", ""))[:40]
    if not samples:
        raise HTTPException(400, "no samples")
    RTT_FILE.parent.mkdir(parents=True, exist_ok=True)
    new_file = not RTT_FILE.exists()
    with RTT_FILE.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["time", "device", "protocol", "distance", "i", "rtt_ms"])
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        for i, ms in enumerate(samples):
            writer.writerow([stamp, device, protocol, distance, i, round(ms, 2)])
    return {"saved": len(samples)}


@router.get("/dashboard")
def dashboard_page():
    if not DASHBOARD_FILE.exists():
        raise HTTPException(404, "client/dashboard.html not found yet")
    return FileResponse(DASHBOARD_FILE)


def lan_ip():
    """The laptop's address on the Wi-Fi (same trick as Student 1's run.py)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))          # no packet is sent; it only picks the interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


@router.get("/dashboard/qr.png")
def dashboard_qr(request: Request):
    if QR_FILE.exists():
        return FileResponse(QR_FILE)
    import qrcode                            # in requirements.txt (Student 1's run.py uses it)
    url = f"http://{lan_ip()}:{request.url.port or 8000}"
    image = qrcode.make(url)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(buffer.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "no-cache"})
