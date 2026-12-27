"""Build the API image, start it and test every endpoint: ``python scripts/check_image.py``. Needs Docker and nothing else."""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import load_test

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "people-analytics-api:check"
MAX_MB = 700
KEY = secrets.token_urlsafe(16)


def docker(*args: str, check: bool = True, stderr: bool = False) -> str:
    done = subprocess.run(["docker", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and done.returncode:
        raise SystemExit(f"docker {args[0]} failed:\n{done.stderr[-3000:]}")
    return (done.stdout + (done.stderr if stderr else "")).strip()


def get(url: str, key: str | None = None) -> tuple[int, dict[str, Any]]:
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError(url)
    req = urllib.request.Request(url, headers={"X-API-Key": key} if key else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # nosec B310 # the local container only, checked above
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def wait_until_up(base: str) -> None:
    for _ in range(60):
        try:
            if get(f"{base}/health")[0] == 200:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise SystemExit("the API did not start within 30 seconds")


def start(*env: str) -> tuple[str, str]:
    """A running container and its address."""
    name = f"pa-check-{secrets.token_hex(4)}"
    settings = [x for pair in (f"PA_API_KEY={KEY}", *env) for x in ("--env", pair)]
    docker(
        "run", "--detach", "--name", name, *settings, "--publish", "127.0.0.1::8080", "--read-only", "--cap-drop", "ALL", IMAGE
    )
    try:
        base = "http://" + docker("port", name, "8080").splitlines()[0]
        wait_until_up(base)
    except SystemExit:
        print(docker("logs", name, check=False))
        docker("rm", "--force", name, check=False)
        raise
    return name, base


def check_load() -> tuple[str, bool]:
    name, base = start("PA_RATE_LIMIT=1000000")
    try:
        result = load_test.measure(base.removeprefix("http://"), KEY)
    finally:
        docker("rm", "--force", name, check=False)
    return f"{load_test.CLIENTS} clients at once, 95th percentile under {load_test.TARGET_MS} ms: {result}", load_test.met(result)


def main() -> int:
    docker("build", "--quiet", "--tag", IMAGE, ".")
    size = int(docker("image", "inspect", IMAGE, "--format", "{{.Size}}")) / 1e6
    name, base = start()
    try:
        health, catalogue = get(f"{base}/health"), get(f"{base}/kpis", KEY)
        unit, risk = get(f"{base}/kpis/Sales", KEY), get(f"{base}/attrition-risk/All", KEY)
        files = docker("exec", name, "sh", "-c", "find /app -type f").splitlines()
        results = {
            f"image under {MAX_MB} MB (is {size:.0f})": size < MAX_MB,
            "health is open and quality passed": health[0] == 200 and health[1]["data_quality_passed"] is True,
            "ready to serve": get(f"{base}/ready")[0] == 200,
            "documentation is closed": get(f"{base}/docs")[0] == get(f"{base}/openapi.json")[0] == 404,
            "KPI catalogue": catalogue[0] == 200 and len(catalogue[1]) == 10,
            "KPIs for a unit": unit[0] == 200 and len(unit[1]["kpis"]) == 10,
            "team risk": risk[0] == 200 and len(risk[1]["teams"]) == 48,
            "unknown unit gives 404": get(f"{base}/kpis/Nowhere", KEY)[0] == get(f"{base}/attrition-risk/Nowhere", KEY)[0] == 404,
            "no key gives 401": get(f"{base}/kpis")[0]
            == get(f"{base}/kpis/Sales")[0]
            == get(f"{base}/attrition-risk/All")[0]
            == 401,
            "wrong key gives 401": get(f"{base}/kpis/Sales", "wrong")[0] == 401,
            "does not run as root": docker("exec", name, "id", "-u") != "0",
            "holds no secrets, raw data or tests": not [f for f in files if "/.env" in f or "/data/raw" in f or "/tests/" in f],
            "holds no modelling library": docker("exec", name, "pip", "list").lower().count("lightgbm") == 0,
        }
        flood = [get(f"{base}/kpis", "wrong")[0] for _ in range(130)]  # last: it uses up this address's requests
        results["a flood gives 429, health still answers"] = 429 in flood and get(f"{base}/health")[0] == 200
        lines = [json.loads(x) for x in docker("logs", name, stderr=True).splitlines()]  # fails if a line is not JSON
        audit = [x for x in lines if x["message"] == "data request"]
        results["audit log has a line per data request"] = {x["status"] for x in audit} == {200, 401, 404, 429}
        results["no key in the logs"] = KEY not in json.dumps(lines)
    finally:
        docker("rm", "--force", name, check=False)
    what, ok = check_load()
    results[what] = ok
    for what, ok in results.items():
        print("PASS" if ok else "FAIL", what)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
