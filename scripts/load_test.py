"""Load test of the API with 10 clients at once: ``python scripts/load_test.py``. Starts its own local server; takes about 15 seconds.

``scripts/check_image.py`` runs the same test against the container.
"""

from __future__ import annotations

import http.client
import os
import secrets
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENTS = 10
SECONDS = 10.0
TARGET_MS = 500  # 95th percentile, from docs/success-metrics.md
PATHS = ("/kpis", "/kpis/All", "/kpis/Sales", "/attrition-risk/All", "/attrition-risk/Sales")


def _client(host: str, key: str, until: float) -> tuple[list[float], int]:
    """One client asking for one thing after another on an open connection. Times in ms, and the number of failures."""
    times, failed, n = [], 0, 0
    conn = http.client.HTTPConnection(host, timeout=20)
    while time.perf_counter() < until:
        start = time.perf_counter()
        try:
            conn.request("GET", PATHS[n % len(PATHS)], headers={"X-API-Key": key})
            resp = conn.getresponse()
            resp.read()
            failed += resp.status != 200
        except (OSError, http.client.HTTPException):
            failed += 1
            conn.close()  # the next request opens a new one
        times.append((time.perf_counter() - start) * 1000)
        n += 1
    conn.close()
    return times, failed


def measure(host: str, key: str, seconds: float = SECONDS) -> dict[str, float]:
    until = time.perf_counter() + seconds
    with ThreadPoolExecutor(CLIENTS) as pool:
        results = list(pool.map(lambda _: _client(host, key, until), range(CLIENTS)))
    times = sorted(t for ts, _ in results for t in ts)
    return {
        "requests": len(times),
        "failed": sum(f for _, f in results),
        "per_second": round(len(times) / seconds, 1),
        "p50_ms": round(times[len(times) // 2], 1),
        "p95_ms": round(times[int(len(times) * 0.95)], 1),
        "max_ms": round(times[-1], 1),
    }


def met(result: dict[str, float]) -> bool:
    return result["failed"] == 0 and result["p95_ms"] < TARGET_MS


def main() -> int:
    key = secrets.token_urlsafe(16)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {"PA_API_KEY": key, "PA_RATE_LIMIT": "1000000", "PYTHONPATH": str(ROOT / "src")}
    cmd = [sys.executable, "-m", "uvicorn", "pa.api:app", "--port", str(port)]
    server = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise SystemExit("the API did not start")
        result = measure(f"127.0.0.1:{port}", key)
    finally:
        server.terminate()
        server.wait()
    print(f"{CLIENTS} clients for {SECONDS:.0f} seconds: {result}")
    print("PASS" if met(result) else "FAIL", f"95th percentile under {TARGET_MS} ms and no failed request")
    return 0 if met(result) else 1


if __name__ == "__main__":
    sys.exit(main())
