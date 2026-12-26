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

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "people-analytics-api:check"
MAX_MB = 700
KEY = secrets.token_urlsafe(16)


def docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(["docker", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if check and done.returncode:
        raise SystemExit(f"docker {args[0]} failed:\n{done.stderr[-3000:]}")
    return done.stdout.strip()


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


def main() -> int:
    docker("build", "--quiet", "--tag", IMAGE, ".")
    size = int(docker("image", "inspect", IMAGE, "--format", "{{.Size}}")) / 1e6
    name = f"pa-check-{secrets.token_hex(4)}"
    docker("run", "--detach", "--name", name, "--env", f"PA_API_KEY={KEY}", "--publish", "127.0.0.1::8080",
           "--read-only", "--cap-drop", "ALL", IMAGE)  # fmt: skip
    try:
        base = "http://" + docker("port", name, "8080").splitlines()[0]
        try:
            wait_until_up(base)
        except SystemExit:
            print(docker("logs", name, check=False))
            raise
        health, catalogue = get(f"{base}/health"), get(f"{base}/kpis", KEY)
        unit, risk = get(f"{base}/kpis/Sales", KEY), get(f"{base}/attrition-risk/All", KEY)
        files = docker("exec", name, "sh", "-c", "find /app -type f").splitlines()
        results = {
            f"image under {MAX_MB} MB (is {size:.0f})": size < MAX_MB,
            "health is open and quality passed": health[0] == 200 and health[1]["data_quality_passed"] is True,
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
    finally:
        docker("rm", "--force", name, check=False)
    for what, ok in results.items():
        print("PASS" if ok else "FAIL", what)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
