"""The API: contract, errors, key, limits, readiness, headers and logs. Uses the published reference run, so it needs no pipeline."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys

import load_test
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pa import api, logs
from pa.config import OUTPUTS, ROOT

KEY = {"X-API-Key": "secret"}
FILES = (api.KPIS, api.RISK, "dq_report.json", "manifest.json")


@pytest.fixture
def out(tmp_path, monkeypatch):
    for name in FILES:
        shutil.copy2(OUTPUTS / name, tmp_path)
    monkeypatch.setenv("PA_OUTPUTS", str(tmp_path))
    monkeypatch.setenv("PA_API_KEY", "secret")
    for name in ("PA_RATE_LIMIT", "PA_API_DOCS"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def client(out) -> TestClient:
    return TestClient(api.create_app())


def _audit(caplog) -> list[dict]:
    return [r.fields for r in caplog.records if r.getMessage() == "data request"]


# ---------------------------------------------------------------- contract
def test_responses_hold_exactly_the_documented_fields(client) -> None:
    kpis = client.get("/kpis", headers=KEY).json()
    assert len(kpis) == 10
    assert all(set(d) == {"label", "definition", "unit", "better", "owner", "grain"} for d in kpis.values())
    unit = client.get("/kpis/Sales", headers=KEY).json()
    assert set(unit) == {"business_unit", "month", "kpis"} and {r["kpi"] for r in unit["kpis"]} == set(kpis)
    assert all(set(r) == {"kpi", "value", "value_last_year", "change"} for r in unit["kpis"])
    risk = client.get("/attrition-risk/All", headers=KEY).json()
    assert set(risk) == {"business_unit", "grain", "teams"} and len(risk["teams"]) == 48
    fields = {"org_unit", "headcount", "expected_exits_6m", "expected_rate_6m", "band", "top_drivers", "as_of"}
    assert all(set(t) == fields for t in risk["teams"])


def test_values_match_the_published_files(client, out) -> None:
    table = pd.read_parquet(out / api.KPIS)
    want = table[(table["month"] == table["month"].max()) & (table["business_unit"] == "Sales")].set_index("kpi")["value"]
    body = client.get("/kpis/Sales", headers=KEY).json()
    assert body["month"] == table["month"].max().strftime("%Y-%m")
    for row in body["kpis"]:
        assert (row["value"] is None and pd.isna(want[row["kpi"]])) or row["value"] == want[row["kpi"]]
    teams = client.get("/attrition-risk/Sales", headers=KEY).json()["teams"]
    risk = pd.read_parquet(out / api.RISK)
    assert teams == risk[risk["business_unit"] == "Sales"][list(teams[0])].to_dict("records")


def test_a_hidden_value_is_null(client, out) -> None:
    table = pd.read_parquet(out / api.KPIS)
    table.loc[(table["kpi"] == "hires") & (table["business_unit"] == "Sales"), "value"] = None
    table.to_parquet(out / api.KPIS, index=False)
    rows = {r["kpi"]: r for r in client.get("/kpis/Sales", headers=KEY).json()["kpis"]}
    assert rows["hires"] == {"kpi": "hires", "value": None, "value_last_year": None, "change": None}


def test_a_new_run_is_served_without_a_restart(client, out) -> None:
    before = client.get("/kpis/Sales", headers=KEY).json()["month"]
    table = pd.read_parquet(out / api.KPIS)
    table["month"] += pd.DateOffset(months=1)
    table.to_parquet(out / api.KPIS, index=False)
    assert client.get("/kpis/Sales", headers=KEY).json()["month"] > before


# ---------------------------------------------------------------- key and errors
@pytest.mark.parametrize("path", ["/kpis", "/kpis/All", "/attrition-risk/All"])
def test_every_data_endpoint_needs_the_key(client, monkeypatch, path) -> None:
    assert client.get(path).status_code == 401
    for wrong in ("wrong", "", "secre", "sécret".encode("latin-1")):  # an accent once raised an error in the comparison
        assert client.get(path, headers={"X-API-Key": wrong}).status_code == 401
    assert client.get(path, headers=KEY).status_code == 200
    monkeypatch.delenv("PA_API_KEY")
    assert client.get(path, headers=KEY).status_code == 503


def test_unknown_units_and_paths(client) -> None:
    for path in ("/kpis/Nowhere", "/attrition-risk/Nowhere", "/nothing"):
        assert client.get(path, headers=KEY).status_code == 404
    assert client.post("/kpis", headers=KEY).status_code == 405


def test_an_unexpected_error_is_logged_but_not_shown(client, monkeypatch, caplog) -> None:
    def broken(*_):
        raise RuntimeError("inner detail")

    monkeypatch.setattr(api, "load", broken)
    with caplog.at_level(logging.INFO, "pa.api"):
        got = client.get("/kpis/All", headers=KEY)
    assert got.status_code == 500 and got.json() == {"detail": "internal error"}
    failed = next(r for r in caplog.records if r.levelname == "ERROR")
    assert failed.fields["request_id"] == got.headers["X-Request-ID"] == _audit(caplog)[0]["request_id"]
    assert "inner detail" in logs.JsonFormatter().format(failed)


# ---------------------------------------------------------------- limits
def test_too_many_requests_get_429_and_probes_do_not(out, monkeypatch) -> None:
    monkeypatch.setenv("PA_RATE_LIMIT", "3")
    client = TestClient(api.create_app(clock=lambda: 6_010.0))
    assert [client.get("/kpis").status_code for _ in range(4)] == [401, 401, 401, 429]  # guessing the key is limited too
    limited = client.get("/kpis", headers=KEY)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "50"
    assert client.get("/health").status_code == client.get("/ready").status_code == 200


def test_the_limit_is_per_address_and_ends_with_the_minute() -> None:
    now = [120.0]
    limit = api.RateLimit(2, clock=lambda: now[0])
    assert [limit.wait("a") for _ in range(3)] == [0, 0, 60] and limit.wait("b") == 0
    now[0] = 180.0
    assert limit.wait("a") == 0 and set(limit.seen) == {"a"}
    with pytest.raises(ValueError, match="PA_RATE_LIMIT"):
        api.RateLimit(0)


# ---------------------------------------------------------------- readiness
def test_ready_when_data_can_be_served(client, out) -> None:
    got = client.get("/ready")
    run = json.loads((out / "manifest.json").read_text())["run_id"]
    assert got.status_code == 200
    assert got.json() == {"ready": True, "run_id": run, "checks": {"api_key_set": True, "kpis": True, "attrition_risk": True}}


@pytest.mark.parametrize(
    ("name", "content", "failed"),
    [
        (api.RISK, None, {"attrition_risk"}),
        (api.KPIS, b"not a parquet file", {"kpis"}),
        ("dq_report.json", b'{"passed": false}', {"kpis", "attrition_risk"}),
        ("dq_report.json", b"{cut off", {"kpis", "attrition_risk"}),
        ("manifest.json", None, set()),
    ],
)
def test_not_ready_names_what_is_wrong(client, out, name, content, failed) -> None:
    (out / name).unlink() if content is None else (out / name).write_bytes(content)
    got = client.get("/ready")
    assert {c for c, ok in got.json()["checks"].items() if not ok} == failed
    assert got.status_code == (503 if failed else 200) and got.json()["ready"] is not bool(failed)


def test_not_ready_without_a_key(client, monkeypatch) -> None:
    monkeypatch.delenv("PA_API_KEY")
    assert client.get("/ready").status_code == 503 and client.get("/health").status_code == 200


# ---------------------------------------------------------------- headers and documentation
def test_every_response_has_the_security_headers(client) -> None:
    for path in ("/health", "/ready", "/kpis", "/nothing"):
        got = client.get(path).headers
        assert {k: got[k] for k in api.HEADERS} == api.HEADERS and len(got["X-Request-ID"]) == 32


def test_documentation_is_closed_unless_asked_for(client, monkeypatch) -> None:
    assert [client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404] * 3
    monkeypatch.setenv("PA_API_DOCS", "1")
    opened = TestClient(api.create_app())
    assert opened.get("/docs").status_code == 200 and "Content-Security-Policy" not in opened.get("/docs").headers
    paths = opened.get("/openapi.json").json()["paths"]
    assert set(paths) == {"/health", "/ready", "/kpis", "/kpis/{business_unit}", "/attrition-risk/{business_unit}"}
    assert set(paths["/kpis/{business_unit}"]["get"]["responses"]) >= {"200", "401", "404", "429", "503"}


# ---------------------------------------------------------------- logs
def test_audit_log_says_who_asked_for_what(client, out, caplog) -> None:
    with caplog.at_level(logging.INFO, "pa.api"):
        got = client.get("/kpis/Sales", headers=KEY)
        client.get("/health")
        client.get("/ready")
    (line,) = _audit(caplog)  # probes are not data requests
    assert line["request_id"] == got.headers["X-Request-ID"] and line["duration_ms"] >= 0
    assert line["published_run"] == json.loads((out / "manifest.json").read_text())["run_id"]
    want = {"client": "testclient", "method": "GET", "route": "/kpis/{business_unit}", "business_unit": "Sales", "status": 200}
    assert {k: line[k] for k in want} == want


def test_nothing_a_caller_typed_reaches_the_log(client, caplog) -> None:
    with caplog.at_level(logging.INFO, "pa.api"):
        client.get("/kpis/jane.doe@example.com", headers=KEY)
        client.get("/kpis/All?name=Jane", headers={"X-API-Key": "wrong-Jane"})
        client.get("/people/Jane", headers={"User-Agent": "Jane"})
    text = "".join(logs.JsonFormatter().format(r) for r in caplog.records if r.name == "pa.api")
    assert [a["status"] for a in _audit(caplog)] == [404, 401, 404]
    assert "jane" not in text.lower() and "secret" not in text


def test_the_server_logs_only_json(out) -> None:
    """A real server, because uvicorn sets up its own logging before it loads the app."""
    code = (
        "import threading, time, uvicorn, urllib.request as u\n"
        "s = uvicorn.Server(uvicorn.Config('pa.api:app', port=0))\n"
        "t = threading.Thread(target=s.run); t.start()\n"
        "while not s.started: time.sleep(0.05)\n"
        "port = s.servers[0].sockets[0].getsockname()[1]\n"
        "u.urlopen(u.Request(f'http://127.0.0.1:{port}/kpis/Sales', headers={'X-API-Key': 'secret'})).read()\n"
        "s.should_exit = True; t.join()\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "src", capture_output=True, text=True, check=True, timeout=60)
    lines = [json.loads(x) for x in done.stderr.splitlines()]
    assert not done.stdout and sum(x["message"] == "data request" for x in lines) == 1
    assert all({"time", "level", "logger", "message"} <= set(x) for x in lines)


def test_pipeline_lines_carry_the_run_id() -> None:
    record = logging.LogRecord("pa", logging.INFO, "", 0, "%s done", ("kpis",), None)
    token = logs.run_id.set("20261227T000000Z")
    try:
        line = json.loads(logs.JsonFormatter().format(record))
        logs.run_id.set(None)  # an earlier test in this process may have run the pipeline
        outside_a_run = json.loads(logs.JsonFormatter().format(record))
    finally:
        logs.run_id.reset(token)
    assert line["run_id"] == "20261227T000000Z" and line["message"] == "kpis done"
    assert "run_id" not in outside_a_run


# ---------------------------------------------------------------- load test script
def test_load_test_passes_only_when_fast_and_without_failures() -> None:
    assert load_test.met({"failed": 0, "p95_ms": 499.0})
    assert not load_test.met({"failed": 1, "p95_ms": 10.0}) and not load_test.met({"failed": 0, "p95_ms": 500.0})
