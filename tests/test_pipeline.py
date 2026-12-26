"""Integration tests on one small end-to-end run (see conftest.py)."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace

import duckdb
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from pa import cli, config, ingest
from pa.models.attrition import SNAPSHOT_STEP, TEST_FIRST_IDX, TRAIN_LAST_IDX
from pa.suppress import is_safe


def _con(paths: cli.Paths) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(paths.warehouse), read_only=True)


def test_generator_headcount_identity(pipeline) -> None:
    paths, _ = pipeline
    monthly = json.loads((paths.raw / "ground_truth.json").read_text())["monthly"]
    for m in monthly:
        assert m["start_headcount"] + m["hires"] - m["voluntary_exits"] - m["involuntary_exits"] == m["end_headcount"]
    for a, b in zip(monthly, monthly[1:], strict=False):
        assert a["end_headcount"] == b["start_headcount"]


def test_warehouse_reproduces_generator(pipeline) -> None:
    paths, _ = pipeline
    truth = pd.DataFrame(json.loads((paths.raw / "ground_truth.json").read_text())["monthly"])
    con = _con(paths)
    try:
        wh = con.execute("""SELECT strftime(month, '%Y-%m-%d') AS month, sum(headcount_end) AS end_headcount,
                                   sum(voluntary_exits) AS voluntary_exits, sum(hires) AS hires
                            FROM mart_unit_month GROUP BY 1 ORDER BY 1""").df()
    finally:
        con.close()
    merged = truth.merge(wh, on="month", suffixes=("", "_wh"))
    assert len(merged) == len(truth)
    for col in ("end_headcount", "voluntary_exits", "hires"):
        assert (merged[col] == merged[f"{col}_wh"]).all(), col


def test_quality_passes_on_clean_data(pipeline) -> None:
    paths, summary = pipeline
    assert summary["quality_passed"] is True


def test_no_identifiers_or_protected_attributes_past_the_boundary(pipeline) -> None:
    paths, _ = pipeline
    for f in paths.clean.glob("*.parquet"):
        df = pd.read_parquet(f)
        ingest.assert_no_identifiers(df, f.name)
        assert not {"gender", "nationality", "date_of_birth", "birth_year"} & set(df.columns), f.name
    con = _con(paths)
    try:
        cols = {r[0] for r in con.execute("SELECT column_name FROM information_schema.columns").fetchall()}
    finally:
        con.close()
    assert not {"gender", "nationality", "birth_year", "date_of_birth"} & cols


def test_published_outputs_are_aggregate_only(pipeline) -> None:
    paths, _ = pipeline
    for f in list(paths.outputs.glob("*.parquet")) + list(paths.powerbi.glob("*.csv")):
        df = pd.read_parquet(f) if f.suffix == ".parquet" else pd.read_csv(f, nrows=5)
        assert not {"pid", "manager_pid", "hired_pid", "candidate_id"} & set(df.columns), f.name
    risk = pd.read_parquet(paths.outputs / "attrition_team_risk.parquet")
    assert is_safe(risk, "headcount", ["expected_exits_6m", "expected_rate_6m", "top_drivers"])


def test_power_bi_export_hides_individuals_and_small_groups(pipeline) -> None:
    paths, _ = pipeline
    assert not (paths.powerbi / "fct_requisition.csv").exists()  # one row per hire, with a salary-based fee
    small = lambda s: s.between(1, config.MIN_CELL - 1).any()  # noqa: E731
    year = pd.read_csv(paths.powerbi / "fct_unit_year.csv")
    assert year.groupby("org_unit").size().max() == 5 and year["voluntary_exits"].notna().any()
    month = pd.read_csv(paths.powerbi / "fct_unit_month.csv")
    funnel = pd.read_csv(paths.powerbi / "fct_funnel.csv")
    kpi = pd.read_csv(paths.powerbi / "fct_kpi.csv")
    for name, col in {
        **{c: year[c] for c in ("avg_headcount", "hires", "voluntary_exits", "regretted_exits")},
        "headcount_end": month["headcount_end"],
        **{f"funnel {c}": funnel[c] for c in ("screened", "interviewed", "offered", "hired")},
        "hires kpi": kpi.loc[kpi["kpi"] == "hires", "value"],
    }.items():
        assert not small(col), name
    assert funnel.loc[funnel["hired"].isna(), ["application_to_hire", "offer_acceptance"]].isna().all(axis=None)
    assert month.loc[month["headcount_end"].isna(), ["avg_engagement", "avg_compa_ratio"]].isna().all(axis=None)
    org = pd.read_csv(paths.powerbi / "dim_org.csv").set_index("org_unit")["business_unit"]
    blanks = year[year["avg_headcount"].notna()].assign(bu=lambda d: d["org_unit"].map(org))
    hidden = blanks.groupby(["month", "bu"])["hires"].agg(lambda s: s.isna().sum())
    all_blank = year.assign(bu=year["org_unit"].map(org)).groupby(["month", "bu"])["hires"].agg(lambda s: s.isna().sum())
    assert not ((hidden == 1) & (all_blank == 1)).any()


def test_kpis_match_independent_computation(pipeline) -> None:
    paths, _ = pipeline
    kpis = pd.read_parquet(paths.outputs / "kpi_unit_month.parquet")
    con = _con(paths)
    try:
        fem = con.execute("SELECT month, business_unit, active_end, exited_in_month, exit_type FROM fct_employee_month").df()
    finally:
        con.close()
    fem["month"] = pd.to_datetime(fem["month"])
    hc = fem[fem["active_end"]].groupby("month").size()
    vol = fem[fem["exited_in_month"] & (fem["exit_type"] == "Voluntary")].groupby("month").size().reindex(hc.index, fill_value=0)
    expected = (vol.rolling(12).sum() / hc.rolling(12).mean()).dropna()
    got = kpis[(kpis["kpi"] == "voluntary_attrition_12m") & (kpis["business_unit"] == "All")].set_index("month")["value"].dropna()
    pd.testing.assert_series_equal(got.sort_index(), expected.sort_index(), check_names=False, check_freq=False, rtol=1e-9)
    got_hc = kpis[(kpis["kpi"] == "headcount") & (kpis["business_unit"] == "All")].set_index("month")["value"]
    assert (got_hc.sort_index().to_numpy() == hc.sort_index().to_numpy()).all()


def test_attrition_split_has_embargo(pipeline) -> None:
    paths, _ = pipeline
    m = json.loads((paths.outputs / "attrition_metrics.json").read_text())
    assert max(m["train_snapshots"]) <= TRAIN_LAST_IDX < TEST_FIRST_IDX <= min(m["test_snapshots"])
    assert min(m["test_snapshots"]) - max(m["train_snapshots"]) >= 6
    assert all(s % SNAPSHOT_STEP == 0 for s in m["train_snapshots"] + m["test_snapshots"])
    assert max(m["leakage_gini"].values()) <= 0.35
    assert m["models"]["all_features_logistic"]["pr_auc"] > m["models"]["base_rate"]["pr_auc"]


def test_defects_are_caught_and_stop_publication(tmp_path) -> None:
    paths = cli.Paths.under(tmp_path)
    sim = replace(config.SimConfig(), n_initial=600, seed=3, inject_defects=True)
    with pytest.raises(cli.PipelineError):
        cli.run(paths, sim, models=False, key=b"test-only-key")
    dq = json.loads((paths.failed / "dq_report.json").read_text())
    failed = {c["check"] for c in dq["checks"] if not c["passed"]}
    assert {"application_has_req", "payroll_reconciles", "ingest_contract"} <= failed
    issues = json.loads((paths.clean / "ingest_report.json").read_text())["issues"]
    problems = " ".join(i["problem"] for i in issues)
    for needle in ("duplicate", "termination before hire", "Rating", "Base_Pay_Annual"):
        assert needle.lower() in (problems + " " + " ".join(i["column"] for i in issues)).lower(), needle
    assert not paths.outputs.exists() and not paths.powerbi.exists()


def test_failed_run_does_not_reuse_old_results(pipeline, monkeypatch, tmp_path) -> None:
    from pa import alerts, api

    paths, _ = pipeline
    out = tmp_path / "outputs"
    shutil.copytree(paths.outputs, out)
    assert "data_quality" not in {a.rule for a in alerts.evaluate(out)}
    dq = json.loads((out / "dq_report.json").read_text())
    dq["passed"] = dq["checks"][0]["passed"] = False
    (out / "dq_report.json").write_text(json.dumps(dq))
    assert [a.rule for a in alerts.evaluate(out)] == ["data_quality"]
    monkeypatch.setenv("PA_OUTPUTS", str(out))
    monkeypatch.setenv("PA_API_KEY", "secret")
    client = TestClient(api.app)
    assert client.get("/health").json()["data_quality_passed"] is False
    for url in ("/kpis/All", "/attrition-risk/All"):
        assert client.get(url, headers={"X-API-Key": "secret"}).status_code == 503


def test_stability_summary_reads_a_finished_run(pipeline) -> None:
    from pa import stability

    paths, _ = pipeline
    row = stability.summarise(7, paths.outputs)
    assert row["driver_signs_right"] <= 10 and row["team_validation"]["snapshots"] == [42, 48]
    one = {"team_periods": 2, "people": 100, "expected_exits": 12.0, "observed_exits": 10}
    pooled = stability.pool_bands([{"team_validation": {"bands": {"high": one}}}] * 2)
    assert pooled["high"]["observed_exits"] == 20 and pooled["high"]["observed_rate"] == 0.1


def test_api_is_keyed_and_team_level(pipeline, monkeypatch) -> None:
    paths, _ = pipeline
    from pa import api

    monkeypatch.setenv("PA_OUTPUTS", str(paths.outputs))
    client = TestClient(api.app)
    assert client.get("/health").json()["status"] == "ok"
    monkeypatch.delenv("PA_API_KEY", raising=False)
    assert client.get("/kpis/All").status_code == 503
    monkeypatch.setenv("PA_API_KEY", "secret")
    assert client.get("/kpis/All", headers={"X-API-Key": "wrong"}).status_code == 401
    ok = client.get("/attrition-risk/Sales", headers={"X-API-Key": "secret"})
    assert ok.status_code == 200 and ok.json()["grain"] == "team"
    assert "pid" not in ok.text
    k = client.get("/kpis/All", headers={"X-API-Key": "secret"}).json()
    assert {r["kpi"] for r in k["kpis"]} >= {"headcount", "voluntary_attrition_12m"}
    assert client.get("/kpis/Nowhere", headers={"X-API-Key": "secret"}).status_code == 404


def test_report_pack_renders(pipeline) -> None:
    paths, summary = pipeline
    html = (paths.outputs / "reports" / "all.html").read_text()
    assert "Synthetic data" in html and "nan" not in html.lower().replace("finance", "")
    assert len(summary["reports"]) == 7


@pytest.mark.slow
def test_full_scale_recovers_planted_effects(tmp_path) -> None:
    """Full 7,700-person run: planted pay gaps and the promotion gap must be recovered."""
    paths = cli.Paths.under(tmp_path)
    summary = cli.run(paths, config.SimConfig(), key=b"test-only-key")
    models = summary["models"]
    assert sorted(models["pay_flagged"]) == ["Engineering|4", "Sales|3", "Sales|4"]
    assert models["promotion_gap_ci_covers"] is True
    rec = pd.read_parquet(paths.outputs / "survival_recovery.parquet")
    assert rec["same_sign"].all()
    assert np.mean(rec["ci_covers_planted"]) >= 0.6


def test_model_frames_have_a_stable_order(pipeline) -> None:
    from pa.models.common import snapshot_frame
    from pa.models.survival import person_months

    paths, _ = pipeline
    for load in (snapshot_frame, person_months):
        a, b = load(paths.warehouse), load(paths.warehouse)
        assert (a["pid"].to_numpy() == b["pid"].to_numpy()).all(), load.__name__
        assert (a["month"].to_numpy() == b["month"].to_numpy()).all(), load.__name__


def test_job_state_has_one_row_per_worker_and_day(pipeline) -> None:
    paths, _ = pipeline
    con = _con(paths)
    try:
        ties = con.execute(
            "SELECT count(*) FROM (SELECT pid, effective_date FROM int_job_state GROUP BY ALL HAVING count(*) > 1)"
        ).fetchone()[0]
        dups = con.execute(
            "SELECT count(*) FROM (SELECT pid, month FROM fct_employee_month GROUP BY ALL HAVING count(*) > 1)"
        ).fetchone()[0]
    finally:
        con.close()
    assert ties == 0 and dups == 0
