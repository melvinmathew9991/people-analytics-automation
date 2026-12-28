"""Runs are repeatable and traceable, models are chosen away from the test data, and raw data is deleted on time."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from pa import api, cli, config, generator, ingest, lock, manifest, retention, targets
from pa.models import attrition, forecast, leakage, mobility, pay_equity, survival
from pa.models.common import FEATURES, snapshot_frame


def _manifest(paths) -> dict:
    return json.loads((paths.outputs / manifest.NAME).read_text())


# ---------------------------------------------------------------- repeatable
@pytest.fixture(scope="module")
def other_key(pipeline, tmp_path_factory):
    """The shared run's own raw exports, processed again under a different secret key."""
    first, _ = pipeline
    paths = cli.Paths.under(tmp_path_factory.mktemp("other_key"))
    paths.make()
    for name in (*ingest.SCHEMAS, generator.TRUTH):
        shutil.copy2(first.raw / name, paths.raw / name)
    cli.run(paths, generate=False, key=b"a-completely-different-key")
    return paths


def test_the_secret_key_does_not_change_any_result(pipeline, other_key) -> None:
    a, b = _manifest(pipeline[0]), _manifest(other_key)
    assert a["inputs"] == b["inputs"] and len(a["inputs"]) == len(ingest.SCHEMAS)
    for group in ("outputs", "powerbi"):
        assert {f for f in a[group] if a[group][f] != b[group].get(f)} == set() and len(a[group]) == len(b[group]) > 10
    assert a["model"]["sha256"] == b["model"]["sha256"]
    pids = [set(pd.read_parquet(p.clean / "hris_workers.parquet")["pid"]) for p in (pipeline[0], other_key)]
    assert not pids[0] & pids[1]  # the keys really did differ


# ---------------------------------------------------------------- traceable
def test_manifest_names_data_code_and_settings(pipeline) -> None:
    paths, summary = pipeline
    m = _manifest(paths)
    assert m["run_id"] == summary["run_id"] and m["simulation"]["seed"] == 7 and m["settings"] == config.SETTINGS
    assert m["inputs"]["hris_workers.csv"] == manifest.sha256(paths.raw / "hris_workers.csv")
    assert set(m["code"]) == {"commit", "uncommitted_changes"} and m["environment"]["packages"]["lightgbm"]
    assert "test-only-key" not in json.dumps(m)
    assert {"kpi_unit_month.parquet", "attrition_metrics.json", "reports/all.html"} <= set(m["outputs"])
    assert manifest.NAME not in m["outputs"]


def test_a_saved_model_gives_the_published_team_risk(pipeline) -> None:
    paths, summary = pipeline
    model = manifest.load_model(paths.runs / summary["run_id"])
    df = snapshot_frame(paths.warehouse)
    latest = df[df["month_idx"] == df["month_idx"].max()].copy()
    latest["p"] = model.predict_proba(latest[FEATURES])[:, 1]
    exits = latest.groupby("org_unit", observed=True)["p"].sum().round(1)
    shown = pd.read_parquet(paths.outputs / "attrition_team_risk.parquet").set_index("org_unit")["expected_exits_6m"].dropna()
    assert len(shown) > 10 and (exits[shown.index] == shown).all()


def test_a_saved_model_holds_no_person(pipeline) -> None:
    paths, summary = pipeline
    data = (paths.runs / summary["run_id"] / manifest.MODEL).read_bytes()
    pids = pd.read_parquet(paths.clean / "hris_workers.parquet")["pid"]
    assert len(data) < 1_000_000 and not any(p.encode() in data for p in pids)


def test_a_changed_model_is_not_opened(pipeline, tmp_path) -> None:
    paths, summary = pipeline
    run = tmp_path / "run"
    shutil.copytree(paths.runs / summary["run_id"], run)
    with (run / manifest.MODEL).open("ab") as f:
        f.write(b"x")
    with pytest.raises(manifest.ManifestError, match="not opened"):
        manifest.load_model(run)
    (run / manifest.NAME).write_text('{"model": null}')
    with pytest.raises(manifest.ManifestError, match="saved no model"):
        manifest.load_model(run)


def test_verify_finds_a_changed_file(pipeline, tmp_path, capsys) -> None:
    paths, summary = pipeline
    data = tmp_path / "data"
    for folder in (paths.outputs, paths.powerbi, paths.runs):
        shutil.copytree(folder, data / folder.name)
    assert cli.main(["verify", "--base", str(tmp_path)]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["model"] == "matches" and found["changed"] == [] and found["run_id"] == summary["run_id"]
    csv = data / "powerbi" / "fct_kpi.csv"
    unix = csv.read_bytes().replace(b"\r\n", b"\n")
    csv.write_bytes(unix.replace(b"\n", b"\r\n"))
    assert cli.main(["verify", "--base", str(tmp_path)]) == 0  # git may change line endings
    csv.write_bytes(unix.replace(b"1", b"2", 1))
    (data / "outputs" / "forecast.json").unlink()
    capsys.readouterr()
    assert cli.main(["verify", "--base", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["changed"] == ["outputs/forecast.json", "powerbi/fct_kpi.csv"]
    assert cli.main(["verify", "--base", str(tmp_path / "nothing")]) == 1


def test_run_folders_follow_what_is_published(tmp_path) -> None:
    runs, outputs = tmp_path / "runs", tmp_path / "outputs"
    outputs.mkdir()
    for run_id in ("20260101T000000Z", "20260201T000000Z"):  # the second run crashed before it published
        manifest.pending(runs, run_id).mkdir(parents=True)
    (outputs / manifest.NAME).write_text('{"run_id": "20260101T000000Z"}')
    manifest.settle(runs, outputs, tmp_path / "powerbi")
    assert [p.name for p in runs.iterdir()] == ["20260101T000000Z"]
    assert (runs / "20260101T000000Z" / manifest.NAME).exists()


# ---------------------------------------------------------------- fair model choice
def test_model_is_chosen_without_the_test_period(pipeline) -> None:
    paths, _ = pipeline
    df = snapshot_frame(paths.warehouse)
    train, test, _ = attrition.split(df)
    fit, val = attrition.split_validation(train)
    assert (sorted(fit["month_idx"].unique())[-1], sorted(val["month_idx"].unique())) == (24, [30, 33, 36])
    assert test["month_idx"].min() - val["month_idx"].max() >= attrition.EMBARGO
    published = json.loads((paths.outputs / "attrition_metrics.json").read_text())
    scrambled = df.copy()  # wreck every outcome in the test period: the choice and its evidence must not move
    late = scrambled["month_idx"] >= test["month_idx"].min()
    scrambled.loc[late, "label"] = np.random.default_rng(0).permutation(scrambled.loc[late, "label"].to_numpy())
    chosen, evidence = attrition.choose(attrition.split(scrambled)[0], 42)
    assert chosen == published["chosen_model"]
    assert evidence["pr_auc"] == published["selection"]["pr_auc"]


def test_a_leaking_feature_stops_the_run() -> None:
    y = pd.Series([0, 1] * 200)
    with pytest.raises(leakage.LeakageError, match="exit_code"):
        leakage.screen(pd.DataFrame({"exit_code": y * 5, "fine": range(400)}), y)


# ---------------------------------------------------------------- forecast
def _errors(gap: list[float]) -> pd.DataFrame:
    """Backtest errors where drift differs from no change by ``gap`` at each origin, and the other methods are worse."""
    level = {"naive": [2.0] * len(gap), "drift": [2.0 + g for g in gap], "ets_damped": [3.0] * len(gap)}
    return pd.DataFrame(
        [{"business_unit": "A", "origin": o, "model": m, "mase": v} for m, x in level.items() for o, v in enumerate(x)]
    )


def test_no_change_is_forecast_unless_another_method_is_clearly_better() -> None:
    chosen, why = forecast.choose(_errors([-0.5, -0.4] * 10))
    assert chosen == "drift" and why["compared"] == "drift" and why["mase_minus_naive_ci"][1] < 0
    chosen, why = forecast.choose(_errors([-0.9] * 6 + [0.6] * 7 + [-0.3] * 7))  # lower on average, but only in some periods
    assert chosen == "naive" and why["mase_minus_naive"] < 0 < why["mase_minus_naive_ci"][1]
    assert forecast.choose(_errors([0.2] * 20))[0] == "naive"
    assert forecast.choose(_errors([-0.2] * 3))[0] == "drift"  # fewer origins than one block


def test_the_chosen_forecast_is_published_with_ranges(pipeline) -> None:
    paths, _ = pipeline
    f = json.loads((paths.outputs / "forecast.json").read_text())
    assert f["best_model"] == min(f["mean_mase"], key=f["mean_mase"].get)
    assert f["published_model"] == (f["selection"]["compared"] if f["selection"]["mase_minus_naive_ci"][1] < 0 else "naive")
    fc = pd.read_parquet(paths.outputs / "headcount_forecast.parquet")
    assert (fc["forecast_low"] <= fc["forecast_headcount"]).all() and (fc["forecast_headcount"] <= fc["forecast_high"]).all()
    history = pd.read_parquet(paths.outputs / "headcount_history.parquet")
    y = {u: g["headcount"].to_numpy(dtype=float) for u, g in history.groupby("business_unit")}
    again = {u: forecast._forecasts(v, forecast.HORIZON)[f["published_model"]] for u, v in y.items()}
    assert fc.groupby("business_unit")["forecast_headcount"].apply(list).to_dict() == {
        u: [round(v) for v in a] for u, a in again.items()
    }
    total = np.sum(list(again.values()), axis=0)
    assert [r["forecast_headcount"] for r in f["company"]] == [round(v) for v in total]


def test_ranges_use_only_errors_already_known() -> None:
    bt = pd.DataFrame({"origin": [24, 25, 26, 40], "step": 2, "actual": [1.0, 2.0, 3.0, 99.0], "forecast": 0.0, "scale": 1.0})
    assert np.isnan(forecast.half_width(bt, 25, 2))  # no outcome is known yet
    assert forecast.half_width(bt, 27, 2) == 2.0  # origins 24 and 25; the one from 26 comes true in month 28
    assert forecast.half_width(bt, 28, 2) == 3.0


def test_ranges_hold_about_the_promised_share() -> None:
    rng = np.random.default_rng(3)
    months = pd.date_range("2018-01-01", periods=96, freq="MS")
    walks = {f"U{i}": 1000 + rng.normal(0, 5, 96).cumsum() for i in range(6)}
    df = pd.concat([pd.DataFrame({"month": months, "business_unit": u, "headcount": y}) for u, y in walks.items()])
    bt = forecast.backtest(df, forecast.CALIBRATION_ORIGIN)
    held = forecast.coverage(bt[bt["model"] == "naive"])["inside"].mean()
    assert 0.7 <= held <= 0.9


# ---------------------------------------------------------------- payroll, settings, columns
def test_payroll_has_its_own_errors_but_reconciles(pipeline) -> None:
    paths, _ = pipeline
    w = pd.read_csv(paths.raw / "hris_workers.csv", parse_dates=["Hire_Date", "Termination_Date"])
    pay = pd.read_csv(paths.raw / "payroll_headcount.csv", parse_dates=["Pay_Period"])
    on_books = [
        ((w["Hire_Date"] <= m) & ~(w["Termination_Date"] <= m) & (w["Legal_Entity"] == e)).sum()
        for m, e in zip(pay["Pay_Period"], pay["Legal_Entity"], strict=True)
    ]
    gap = (pay["Paid_Headcount"] - on_books).abs()
    assert gap.max() > 0 and gap.mean() < 1  # it is no copy of the HR system, yet close to it


def test_unrequested_columns_stop_at_ingestion(pipeline, tmp_path) -> None:
    paths, _ = pipeline
    for name in ingest.SCHEMAS:
        shutil.copy2(paths.raw / name, tmp_path / name)
    workers = pd.read_csv(tmp_path / "hris_workers.csv", dtype=str)
    workers.assign(Nationality="IN", Home_Address="1 High Street").to_csv(tmp_path / "hris_workers.csv", index=False)
    restricted = tmp_path / "restricted"
    restricted.mkdir()
    (restricted / "quarantine_hris_workers.csv").write_text("from the last intake")
    ingest.run(tmp_path, tmp_path / "clean", restricted, b"k")
    kept = pd.read_parquet(tmp_path / "clean" / "hris_workers.parquet").columns
    assert not {"nationality", "home_address"} & set(kept)
    assert list(pd.read_parquet(restricted / "protected.parquet").columns) == ["pid", "gender", "birth_year"]
    assert not list(restricted.glob("quarantine_*"))  # corrected rows are not kept


def test_the_privacy_threshold_cannot_be_lowered(tmp_path) -> None:
    f = tmp_path / "s.toml"
    f.write_text(config.SETTINGS_FILE.read_text(encoding="utf-8").replace("min_cell = 10", "min_cell = 5"), encoding="utf-8")
    with pytest.raises(ValueError, match="10 or more"):
        config.load_settings(f)


# ---------------------------------------------------------------- deletion
def test_a_successful_run_deletes_the_raw_exports_and_a_failed_one_does_not(tmp_path) -> None:
    paths = cli.Paths.under(tmp_path)
    paths.make()
    (paths.raw / "opm").mkdir()
    (paths.raw / "opm" / "cache.parquet").write_bytes(b"public data")
    sim = replace(config.SimConfig(), n_initial=300, seed=3)
    with pytest.raises(cli.PipelineError):
        cli.run(paths, replace(sim, inject_defects=True), models=False, key=b"k")
    assert (paths.raw / "hris_workers.csv").exists() and list(paths.restricted.glob("quarantine_*.csv"))
    assert not [p for p in paths.runs.iterdir()]
    summary = cli.run(paths, sim, models=False, key=b"k")
    assert summary["raw_files_deleted"] == len(ingest.SCHEMAS)
    assert (
        sorted(p.name for p in paths.raw.iterdir()) == ["ground_truth.json", "opm"]
        and (paths.raw / "opm" / "cache.parquet").exists()
    )
    assert not list(paths.restricted.glob("quarantine_*.csv"))
    assert [p.name for p in paths.runs.iterdir()] == [summary["run_id"]]
    assert (paths.outputs / "reports" / "sales.html").exists()  # the pack also renders without any model result


def test_purge_deletes_only_what_is_past_its_limit(tmp_path) -> None:
    raw, restricted, runs = tmp_path / "raw", tmp_path / "restricted", tmp_path / "runs"
    now = datetime(2026, 12, 26, tzinfo=UTC)
    ages = {
        raw / "hris_workers.csv": 31,
        raw / "perf_reviews.csv": 29,
        raw / "my_own_notes.csv": 400,
        restricted / "quarantine_perf_reviews.csv": 31,
        restricted / "protected.parquet": 400,
    }
    for path, days in ages.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text("x")
        stamp = (now - timedelta(days=days)).timestamp()
        os.utime(path, (stamp, stamp))
    for name in ("20241225T000000Z", "20250101T000000Z", "keepTmeZ"):
        (runs / name).mkdir(parents=True)
    listed = retention.purge(raw, restricted, runs, now, dry_run=True)
    assert all(p.exists() for p in ages) and len(list(runs.iterdir())) == 3
    assert retention.purge(raw, restricted, runs, now) == listed
    assert {p.name for p in ages if not p.exists()} == {"hris_workers.csv", "quarantine_perf_reviews.csv"}
    assert {p.name for p in runs.iterdir()} == {"20250101T000000Z", "keepTmeZ"}


def test_real_exports_are_never_overwritten_and_only_deleted_on_request(pipeline, monkeypatch, tmp_path) -> None:
    """Exports count as real if this program did not write them, or if someone changed them since."""
    done, _ = pipeline
    paths = cli.Paths.under(tmp_path)
    shutil.copytree(done.raw, paths.raw)
    present = list(ingest.SCHEMAS)
    assert generator.simulation(paths.raw, present) == generator.simulation(done.raw, present) != None  # noqa: E711
    fx = paths.raw / "fx_rates.csv"
    fx.write_text(fx.read_text() + "CHF,1.05\n")
    assert generator.simulation(paths.raw, present) is None
    past = (datetime.now(UTC) - timedelta(days=config.SETTINGS["retention"]["raw_days"] + 1)).timestamp()
    os.utime(fx, (past, past))
    before = manifest.hashes(paths.raw)
    assert cli.main(["run", "--base", str(tmp_path)]) == 2
    assert manifest.hashes(paths.raw) == before and not paths.outputs.exists()  # not even the one past its limit is gone

    summary = cli.run(paths, generate=False, models=False, key=b"k")
    assert manifest.hashes(paths.raw) == before and "raw_files_deleted" not in summary
    assert _manifest(paths)["simulation"] is None
    assert "Synthetic data" not in (paths.outputs / "reports" / "all.html").read_text(encoding="utf-8")
    monkeypatch.setenv("PA_OUTPUTS", str(paths.outputs))
    assert api.health().synthetic_data is False
    assert cli.run(paths, generate=False, models=False, key=b"k", delete_raw=True)["raw_files_deleted"] == len(present)


def test_real_data_gets_no_comparison_with_planted_effects(pipeline, tmp_path) -> None:
    paths, _ = pipeline
    prot = pd.read_parquet(paths.restricted / "protected.parquet")
    found = {"pay": pay_equity.run(prot, paths.warehouse, tmp_path), "mobility": mobility.run(prot, paths.warehouse, tmp_path)}
    found["survival"] = survival.run(paths.warehouse, tmp_path)
    assert "planted" not in json.dumps(found) and "planted" not in "".join(p.read_text() for p in tmp_path.glob("*.json"))
    for f in tmp_path.glob("*.parquet"):
        assert not [c for c in pd.read_parquet(f).columns if "planted" in c], f.name
    published = json.loads((paths.outputs / "pay_equity.json").read_text())
    assert found["pay"]["flagged"] == published["flagged"] and published["planted_flag_categories"]


def test_a_second_run_in_the_same_folder_is_refused(tmp_path) -> None:
    folder = cli.Paths.under(tmp_path).warehouse.parent
    with lock.only_one(folder):
        for command in ("run", "rollback"):
            assert cli.main([command, "--base", str(tmp_path)]) == 1
        assert not (tmp_path / "data" / "raw").exists()
    with lock.only_one(folder):  # free again
        pass


def test_purge_command(tmp_path, capsys) -> None:
    assert cli.main(["purge", "--dry-run", "--base", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == {"raw": [], "rejected": [], "runs": []}


# ---------------------------------------------------------------- success targets
def _good(seed: int) -> dict:
    return {
        "seed": seed,
        "chosen_minus_tenure": [0.01, 0.02],
        "team_validation": {"high_over_normal": 1.3},
        "pay_flagged": ["Sales|3"],
        "pay_planted": ["Sales|3", "Sales|4"],
        "pay_covered": 28,
        "pay_reported": 30,
        "highest_gini": 0.2,
        "forecast_coverage": 0.8,
        "gender_recall_gap": [0.01, -0.02, 0.04],
    }


def test_targets_are_reported_as_met_or_missed() -> None:
    good = [_good(s) for s in targets.SEEDS]
    assert len(good) == 10 and [t["met"] for t in targets.check(good)] == [True] * 6 + [None]
    worse = {
        0: {"chosen_minus_tenure": [-0.01, 0.02]},
        1: {"team_validation": {"high_over_normal": None}},
        2: {"pay_flagged": ["Finance|1"]},
        3: {"pay_covered": 20},
        4: {"highest_gini": 0.36},
        5: {"forecast_coverage": 0.6},
    }
    for i, change in worse.items():
        met = [t["met"] for t in targets.check([{**r, **change} for r in good])]
        assert [k for k, ok in enumerate(met) if ok is False] == [i]
    reviewed = targets.check([{**good[0], "gender_recall_gap": [0.05, 0.01, 0.09]}, *good[1:]])[-1]
    assert reviewed["found"] == "excludes zero on seeds [7]"
