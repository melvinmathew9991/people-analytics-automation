"""Commands, downloads and alerts, tested offline: every network or GitHub call is replaced by a local fake."""

from __future__ import annotations

import io
import json
import subprocess
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from pa import alerts, cli, config, fevs, fulton, kpis, marin, mcg, stability, usajobs, warehouse
from pa.models.leakage import LeakageError
from pa.opm import analyse, source


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch) -> None:
    monkeypatch.setattr("time.sleep", lambda _: None)


# ---------------------------------------------------------------- command line
@pytest.mark.parametrize(
    ("argv", "module", "error", "code"),
    [
        (["opm", "--skip-download"], analyse, analyse.OPMQualityError("bad data"), 2),
        (["opm"], source, source.SourceError("offline"), 1),
        (["mcg"], mcg, mcg.MCGError("offline"), 1),
        (["marin"], marin, marin.MarinError("offline"), 1),
        (["fulton"], fulton, fulton.FultonError("offline"), 1),
        (["fevs"], fevs, fevs.FEVSError("offline"), 1),
        (["fevs"], fevs, LeakageError("pay"), 2),
        (["usajobs"], usajobs, usajobs.USAJobsError("offline"), 1),
        (["usajobs"], usajobs, LeakageError("grade"), 2),
        (["stability"], stability, stability.StabilityError("seed 1 failed"), 1),
    ],
)
def test_command_exit_codes(monkeypatch, capsys, argv, module, error, code) -> None:
    target = analyse if module is source else module
    monkeypatch.setattr(target, "run", lambda *a, **k: {"done": True})
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == {"done": True}

    def fail(*a: object, **k: object) -> None:
        raise error

    monkeypatch.setattr(target, "run", fail)
    assert cli.main(argv) == code
    assert capsys.readouterr().out == ""  # a failure prints no result


def test_marin_leakage_stops_publication(monkeypatch) -> None:
    def fail(**k: object) -> None:
        raise LeakageError("tenure")

    monkeypatch.setattr(marin, "run", fail)
    assert cli.main(["marin"]) == 2


def test_run_command_passes_options_and_reports_failure(monkeypatch, tmp_path) -> None:
    seen = {}

    def fake(paths, sim, **k):  # type: ignore[no-untyped-def]
        seen.update(k, base=paths.raw, seed=sim.seed, n=sim.n_initial, defects=sim.inject_defects)
        return {"ok": True}

    monkeypatch.setattr(cli, "run", fake)
    assert cli.main(["run", "--base", str(tmp_path), "--seed", "9", "--employees", "50", "--defects", "--skip-models"]) == 0
    assert seen["base"] == tmp_path / "data" / "raw" and (seen["seed"], seen["n"], seen["defects"]) == (9, 50, True)
    assert seen["models"] is False and seen["generate"] is True
    for error, code in ((cli.PipelineError("dq"), 2), (ValueError("boom"), 1)):

        def fail(*a: object, _error: Exception = error, **k: object) -> None:
            raise _error

        monkeypatch.setattr(cli, "run", fail)
        assert cli.main(["run"]) == code


# ---------------------------------------------------------------- downloads
class Response(io.BytesIO):
    def __enter__(self) -> Response:
        return self


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://x", code, "error", None, None)  # type: ignore[arg-type]


def _serve(monkeypatch, *answers: object) -> list[int]:
    """Make urlopen give each answer in turn; returns a list that grows by one per call."""
    calls: list[int] = []

    def fake(req: object, timeout: int) -> Response:
        answer = answers[min(len(calls), len(answers) - 1)]
        calls.append(1)
        if isinstance(answer, Exception):
            raise answer
        return Response(answer)  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", fake)
    return calls


def test_opm_download_retries_then_writes_whole_file(monkeypatch, tmp_path) -> None:
    calls = _serve(monkeypatch, _http_error(503), urllib.error.URLError("reset"), b"content")
    source._get("https://x", dest=tmp_path / "f.parquet")
    assert len(calls) == 3 and (tmp_path / "f.parquet").read_bytes() == b"content"
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize(("error", "tries"), [(_http_error(404), 1), (_http_error(503), 5), (urllib.error.URLError("x"), 5)])
def test_opm_download_gives_up_with_a_clear_error(monkeypatch, error, tries) -> None:
    calls = _serve(monkeypatch, error)
    with pytest.raises(source.SourceError, match="https://x"):
        source._get("https://x")
    assert len(calls) == tries


def test_opm_fetch_caches_and_deletes_raw_files(monkeypatch, tmp_path) -> None:
    from test_opm import _accessions, _employment, _separations

    month = pd.Period("2024-01", freq="M")
    frames = {"employment": _employment(month, 30, 12), "accessions": _accessions(4), "separations": _separations(2, 1, True)}
    downloads = []

    def fake(url: str, dest: Path | None = None, tries: int = 5, timeout: int = 300) -> bytes | None:
        if dest is None:
            return json.dumps([{"year": 2024, "month": 1, "version": 2}, {"year": 2019, "month": 1, "version": 1}]).encode()
        downloads.append(url)
        frames[url.removeprefix(source.API + "/").split("/")[0]].to_parquet(dest, index=False)
        return None

    monkeypatch.setattr(source, "_get", fake)
    old = tmp_path / "agg" / "stock_employment_202401_v1.parquet"
    old.parent.mkdir()
    old.write_bytes(b"superseded")
    assert source.fetch("2024-01", base=tmp_path) == {"employment": 1, "accessions": 1, "separations": 1}
    assert not list((tmp_path / "files").iterdir()) and not old.exists()  # no record-level file is kept
    stock = pd.read_parquet(tmp_path / "agg" / "stock_employment_202401_v2.parquet")
    assert stock["headcount"].sum() == 42
    assert source.fetch("2024-01", base=tmp_path) == {"employment": 0, "accessions": 0, "separations": 0}
    assert len(downloads) == 3  # the second run downloaded nothing
    with pytest.raises(source.SourceError, match="no employment files"):
        source.fetch("2025-01", base=tmp_path)


def test_montgomery_fetch(monkeypatch, tmp_path) -> None:
    listing = {"results": [{"resource": {"name": n, "id": i}} for n, i in (("Employee Salaries - 2024", "aa"), ("Other", "bb"))]}
    calls = _serve(monkeypatch, OSError("reset"), json.dumps(listing).encode(), b"a,b\n1,2\n", json.dumps(listing).encode())
    assert mcg.fetch(tmp_path) == [2024]
    assert (tmp_path / "salaries_2024.csv").read_bytes() == b"a,b\n1,2\n"
    assert mcg.fetch(tmp_path) == [2024] and len(calls) == 4  # cached: only the listing is read again
    _serve(monkeypatch, b'{"results": []}')
    with pytest.raises(mcg.MCGError, match="no 'Employee Salaries"):
        mcg.fetch(tmp_path)
    _serve(monkeypatch, OSError("down"))
    with pytest.raises(mcg.MCGError, match="down"):
        mcg.fetch(tmp_path)
    with pytest.raises(mcg.MCGError, match="no cached salary files"):
        mcg.run(download=False, base=tmp_path / "empty", out=tmp_path)


def test_marin_fetch_checks_row_count_and_version(monkeypatch, tmp_path) -> None:
    state = {"version": 1, "count": 2, "downloads": 0}

    def fake(url: str) -> bytes:
        if "/api/views/" in url:
            return json.dumps({"rowsUpdatedAt": state["version"]}).encode()
        if "count(*)" in url:
            return json.dumps([{"count": str(state["count"])}]).encode()
        state["downloads"] += 1
        return b"a\n1\n2\n"

    monkeypatch.setattr(marin, "_get", fake)
    marin.fetch(tmp_path)
    marin.fetch(tmp_path)
    assert state["downloads"] == 2  # two files, once each
    state.update(version=2, count=3)  # the portal reports more rows than it sent
    with pytest.raises(marin.MarinError, match="got 2 rows, portal reports 3"):
        marin.fetch(tmp_path)
    monkeypatch.setattr(marin, "_get", lambda url: (_ for _ in ()).throw(mcg.MCGError("down")))
    with pytest.raises(marin.MarinError, match="down"):
        marin.fetch(tmp_path)
    with pytest.raises(marin.MarinError, match="no cached file"):
        marin.run(download=False, base=tmp_path / "empty", out=tmp_path)


# ---------------------------------------------------------------- alerts, warehouse, KPI catalogue
def test_issues_are_created_once(monkeypatch) -> None:
    a, b = alerts.Alert("r", "high", "Sales", "m1"), alerts.Alert("r", "high", "Finance", "m2")
    created = []

    def gh(cmd: list[str], **k: object) -> SimpleNamespace:
        if cmd[2] == "list":
            return SimpleNamespace(stdout=json.dumps([{"title": a.title}]))
        created.append(cmd[cmd.index("--title") + 1])
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(alerts.shutil, "which", lambda _: "gh")
    monkeypatch.setattr(alerts.subprocess, "run", gh)
    assert alerts.open_issues([a, b]) == 1 and created == [b.title]

    def no_create(cmd: list[str], **k: object) -> SimpleNamespace:
        if cmd[2] == "list":
            return SimpleNamespace(stdout="[]")
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(alerts.subprocess, "run", no_create)
    assert alerts.open_issues([a]) == 0

    def no_list(cmd: list[str], **k: object) -> None:
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(alerts.subprocess, "run", no_list)
    assert alerts.open_issues([a]) == 0  # cannot tell what is open, so creates nothing
    monkeypatch.setattr(alerts.shutil, "which", lambda _: None)
    assert alerts.open_issues([a]) == 0


def test_alert_thresholds(tmp_path) -> None:
    assert [a.rule for a in alerts.evaluate(tmp_path)] == ["dq_report_missing"]
    (tmp_path / "dq_report.json").write_text('{"passed": true, "checks": []}')
    months = [pd.Timestamp("2025-01-01"), pd.Timestamp("2026-01-01")]
    values = {
        ("voluntary_attrition_12m", "Sales"): (0.10, 0.13),
        ("voluntary_attrition_12m", "Finance"): (0.10, 0.11),
        ("engagement", "Sales"): (3.6, 3.4),
        ("engagement", "Finance"): (3.6, 3.5),
    }
    rows = [
        {"kpi": k, "business_unit": u, "month": m, "value": v}
        for (k, u), pair in values.items()
        for m, v in zip(months, pair, strict=True)
    ]
    pd.DataFrame(rows).to_parquet(tmp_path / "kpi_unit_month.parquet")
    assert [(a.rule, a.scope) for a in alerts.run(tmp_path)] == [("attrition_rising", "Sales"), ("engagement_falling", "Sales")]


def test_broken_sql_keeps_the_old_warehouse(tmp_path) -> None:
    db, sql = tmp_path / "w.duckdb", tmp_path / "sql"
    db.write_bytes(b"old")
    sql.mkdir()
    (sql / "01_bad.sql").write_text("SELECT * FROM nowhere")
    with pytest.raises(warehouse.WarehouseError, match="01_bad.sql"):
        warehouse.build(tmp_path, db, sql)
    assert db.read_bytes() == b"old"


def test_kpi_catalogue_rejects_incomplete_entry(tmp_path) -> None:
    f = tmp_path / "k.yaml"
    f.write_text("headcount: {label: Headcount}")
    with pytest.raises(kpis.KPIError, match="headcount: missing fields"):
        kpis.catalogue(f)


def test_stability_runs_every_seed_and_names_a_failure(monkeypatch, tmp_path) -> None:
    bands = {"high": {"team_periods": 1, "people": 100, "expected_exits": 9.0, "observed_exits": 10}}

    def ok(cmd: list[str], **k: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(stability.subprocess, "run", ok)
    monkeypatch.setattr(stability, "summarise", lambda seed, out: {"seed": seed, "team_validation": {"bands": bands}})
    result = stability.run([1, 2], jobs=2, out=tmp_path)
    assert [r["seed"] for r in result["runs"]] == [1, 2] and result["team_bands_pooled"]["high"]["people"] == 200
    assert json.loads((tmp_path / "stability.json").read_text()) == result
    monkeypatch.setattr(stability.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stderr="out of memory"))
    with pytest.raises(stability.StabilityError, match="seed 1 failed: out of memory"):
        stability.run([1], out=tmp_path)


def test_missing_key_warns_and_is_random(monkeypatch) -> None:
    monkeypatch.delenv("PA_HMAC_KEY", raising=False)
    with pytest.warns(UserWarning, match="PA_HMAC_KEY not set"):
        first = config.hmac_key()
    with pytest.warns(UserWarning):
        assert config.hmac_key() != first
