"""Drift is noticed, earlier predictions are checked, an earlier run can be restored, and old files go even when runs fail."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from conftest import SMALL
from pa import alerts, cli, config, manifest, rollback
from pa.models import monitor
from pa.models.common import snapshot_frame
from test_app import _app
from test_suppression import small_counts


@pytest.fixture(scope="module")
def frame(pipeline) -> pd.DataFrame:
    return snapshot_frame(pipeline[0].warehouse)


def _drifted(df: pd.DataFrame) -> set[str]:
    return {f["feature"] for f in monitor.input_drift(df)["features"] if f["drifted"]}


def _rules(found: dict) -> dict[str, str]:
    return {a.rule: a.severity for a in alerts._drift(found)}


# ---------------------------------------------------------------- inputs
def test_stability_index() -> None:
    a = pd.Series(np.arange(1000.0))
    assert monitor.psi(a, a) == 0
    half = pd.Series(["x"] * 50 + ["y"] * 50), pd.Series(["x"] * 75 + ["y"] * 25)
    assert monitor.psi(*half) == pytest.approx(0.25 * np.log(1.5) - 0.25 * np.log(0.5))
    assert monitor.psi(a, a.where(a % 5 != 0)) > 0.1  # one in five values lost
    assert monitor.psi(half[0].astype("category"), pd.Series(["x"] * 50 + ["new"] * 50, dtype="category")) > 1


def test_nothing_drifts_in_a_normal_run(pipeline) -> None:
    found = json.loads((pipeline[0].outputs / monitor.NAME).read_text())
    assert not [f for f in found["inputs"]["features"] if f["drifted"]] and _rules(found) == {}
    assert (found["inputs"]["month"], found["inputs"]["compared_with"]) == ("2026-09", "2025-09")
    assert found["predictions"] is None and found["next_comparison"] == "2027-03"


@pytest.mark.parametrize(
    ("feature", "change"),
    [
        ("compa_ratio", lambda s: s * 0.9),  # a wrong exchange rate
        ("engagement_score", lambda s: s - 0.5),  # a new survey scale
        ("rating", lambda s: s.where(np.arange(len(s)) % 3 != 0)),  # a third of the ratings missing
        ("hire_source", lambda s: s.astype(object).where(np.arange(len(s)) % 3 != 0, "Unknown").astype("category")),
    ],
)
def test_a_planted_change_raises_an_alert(pipeline, frame, tmp_path, feature, change) -> None:
    df, now = frame.copy(), frame["month_idx"] == frame["month_idx"].max()
    df[feature] = df[feature].astype(object) if feature == "hire_source" else df[feature]
    df.loc[now, feature] = change(frame.loc[now, feature]).astype(df[feature].dtype)
    assert _drifted(df) == {feature}
    out = tmp_path / "outputs"
    shutil.copytree(pipeline[0].outputs, out)
    found = json.loads((out / monitor.NAME).read_text())
    (out / monitor.NAME).write_text(json.dumps(found | {"inputs": monitor.input_drift(df)}))
    assert [a.scope for a in alerts.evaluate(out) if a.rule == "input_drift"] == [feature]


# ---------------------------------------------------------------- model
def _scores(factors: list[float], seed: int = 0, last_random: bool = False) -> pd.DataFrame:
    """Four snapshots of 4,000 people whose exits happen ``factors`` times as often as the model expects."""
    rng, parts = np.random.default_rng(seed), []
    for i, k in enumerate(factors):
        p = rng.beta(1, 14, 4000)
        y = (rng.random(4000) < np.clip(p * k, 0, 1)).astype(int)
        if last_random and i == len(factors) - 1:
            y = rng.permutation(y)
        month = pd.Timestamp("2025-01-01") + pd.DateOffset(months=3 * i)
        parts.append(pd.DataFrame({"pid": np.arange(4000), "month": month, "month_idx": 42 + 3 * i, "label": y, "p": p}))
    return pd.concat(parts, ignore_index=True)


@pytest.mark.parametrize(
    ("scores", "want"),
    [
        (_scores([1, 1, 1, 1]), {}),
        (_scores([1, 1, 1, 2]), {"model_calibration": "medium"}),
        (_scores([1, 1, 2, 2]), {"model_calibration": "high"}),
        (_scores([1, 1, 0.5, 1]), {}),  # it recovered
        (_scores([1, 1, 1, 1], last_random=True), {"model_ranking": "medium"}),
    ],
)
def test_a_worse_model_raises_an_alert(pipeline, scores, want) -> None:
    found = json.loads((pipeline[0].outputs / monitor.NAME).read_text())
    assert _rules(found | {"model": monitor.model_drift(scores)}) == want


# ---------------------------------------------------------------- predictions, six months later
def _teams(sizes: list[int], exits: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    made = pd.Timestamp("2026-09-01")
    people = [(f"T{i}", int(j < k)) for i, (n, k) in enumerate(zip(sizes, exits, strict=True)) for j in range(n)]
    df = pd.DataFrame(people, columns=["org_unit", "label"]).assign(month=made)
    n = pd.Series(sizes, dtype="Int64").where(pd.Series(sizes) >= 10)
    risk = pd.DataFrame({"org_unit": [f"T{i}" for i in range(len(sizes))], "headcount": n, "expected_rate_6m": 0.1})
    risk["expected_exits_6m"] = (n * 0.1).astype("float64")
    risk["band"] = ["high" if i % 2 else "normal" for i in range(len(sizes))]
    return df, risk.astype({"expected_rate_6m": "float64"})


def test_predictions_are_compared_with_what_happened() -> None:
    made = pd.Timestamp("2026-09-01")
    found = monitor.compare(*(lambda d, r: (d, made, "id", r))(*_teams([200, 200, 200, 200], [20, 21, 19, 60])))
    assert found["observed_exits"] == 120 and found["expected_exits"] == 80 and found["drifted"]
    assert found["teams_outside_range"] == 1 and found["until"] == "2027-03"
    assert found["bands"]["high"] == {"teams": 2, "people": 400, "expected_exits": 40.0, "observed_exits": 81}


def test_few_exits_are_not_given_away() -> None:
    made = pd.Timestamp("2026-09-01")
    df, risk = _teams([200, 100, 200, 100], [30, 2, 30, 3])  # five people left the high band
    bands = monitor.compare(df, made, "id", risk)["bands"]
    assert bands["high"]["observed_exits"] is None and bands["normal"]["observed_exits"] is None
    df, risk = _teams([200, 200, 8], [30, 30, 4])  # four left a team too small to show
    found = monitor.compare(df, made, "id", risk)
    assert found["observed_exits"] is None and found["expected_over_observed"] is None and "suppressed" not in found["bands"]
    assert None in {b["observed_exits"] for b in found["bands"].values()}


@pytest.fixture(scope="module")
def later(pipeline, tmp_path_factory):
    """The shared company six months on, run in the same place."""
    first, _ = pipeline
    paths = cli.Paths.under(tmp_path_factory.mktemp("later"))
    for a, b in ((first.outputs, paths.outputs), (first.powerbi, paths.powerbi), (first.runs, paths.runs)):
        shutil.copytree(a, b)
    (paths.outputs / "opm").mkdir()
    (paths.outputs / "opm" / "k.txt").write_text("another command")
    summary = cli.run(paths, replace(SMALL, months=66), key=b"test-only-key")
    return paths, summary


def test_six_months_later_the_run_checks_its_earlier_predictions(pipeline, later) -> None:
    (first, before), (paths, _) = pipeline, later
    past = json.loads((paths.outputs / monitor.NAME).read_text())["predictions"]
    assert past["run_id"] == before["run_id"] and (past["made_for"], past["until"]) == ("2026-09", "2027-03")
    df = snapshot_frame(paths.warehouse)
    then = df[df["month"] == "2026-09-01"]
    risk = pd.read_parquet(first.outputs / monitor.TEAM_RISK)
    assert past["expected_exits"] == pytest.approx(risk["expected_exits_6m"].sum(), abs=0.1)
    shown = set(risk.loc[risk["expected_exits_6m"].notna(), "org_unit"])
    exits = then.loc[then["org_unit"].isin(shown), "label"].sum()
    assert past["observed_exits"] in (None, exits) and exits > 10
    assert small_counts(paths.outputs, paths.powerbi) == []


def test_only_the_same_company_is_compared(pipeline, tmp_path) -> None:
    first, _ = pipeline
    sim = json.loads((first.outputs / manifest.NAME).read_text())["simulation"]
    assert len(monitor.earlier_predictions(first.runs, sim | {"months": 66})) == 1
    assert monitor.earlier_predictions(first.runs, sim | {"seed": 8}) == {} == monitor.earlier_predictions(first.runs, None)
    shutil.copytree(first.runs, tmp_path / "runs")
    file = next((tmp_path / "runs").rglob(monitor.TEAM_RISK))
    pd.read_parquet(file).assign(expected_exits_6m=1.0).to_parquet(file)
    with pytest.raises(manifest.ManifestError, match="changed"):
        monitor.earlier_predictions(tmp_path / "runs", sim)


def test_the_dashboard_shows_all_three_checks(pipeline, later, monkeypatch) -> None:
    for paths, text in ((pipeline[0], "can be checked in March 2027"), (later[0], "teams landed outside the range")):
        at = _app(monkeypatch, paths.outputs)
        assert not at.exception
        demo = next(t for t in at.tabs if t.label == "Product demo")
        checks = next(t for t in demo.tabs if t.label == "Checks")
        page = [m.value for m in checks.markdown]
        assert any(text in m for m in page), page
        assert {"Has the data changed?", "Does the attrition model still hold?"} <= {e.label for e in checks.expander}


def test_the_monthly_workflow_hands_over_files_the_check_can_read(tmp_path) -> None:
    """The same copies as in monthly.yml, on the committed reference run."""
    text = (config.ROOT / ".github" / "workflows" / "monthly.yml").read_text(encoding="utf-8")
    assert "data/runs/$run_id" in text and '"$folder/published/outputs/"' in text
    m = json.loads((config.OUTPUTS / manifest.NAME).read_text())
    folder = tmp_path / m["run_id"]
    (folder / "published" / "outputs").mkdir(parents=True)
    shutil.copy2(config.OUTPUTS / manifest.NAME, folder)
    shutil.copy2(config.OUTPUTS / monitor.TEAM_RISK, folder / "published" / "outputs")
    found = monitor.earlier_predictions(tmp_path, m["simulation"] | {"months": 66})
    assert list(found) == [pd.Timestamp("2026-09-01")]


# ---------------------------------------------------------------- rollback
def _published(paths: cli.Paths) -> dict[str, str]:
    return {f"{d.name}/{k}": v for d in (paths.outputs, paths.powerbi) for k, v in manifest.hashes(d).items()}


def test_rollback_restores_the_run_before_and_forward_again(pipeline, later, tmp_path, capsys) -> None:
    (first, before), (done, after) = pipeline, later
    paths = cli.Paths.under(tmp_path)
    for a, b in ((done.outputs, paths.outputs), (done.powerbi, paths.powerbi), (done.runs, paths.runs)):
        shutil.copytree(a, b)
    newest, base = _published(paths), ["rollback", "--base", str(tmp_path)]
    assert cli.main([*base, "--list"]) == 0 and json.loads(capsys.readouterr().out) == [before["run_id"], after["run_id"]]
    assert cli.main([*base, "--reason", "wrong exchange rate"]) == 0
    assert _published(paths) == _published(first) | {"outputs/opm/k.txt": newest["outputs/opm/k.txt"]}
    line = json.loads((paths.runs / rollback.LOG).read_text())
    assert (line["from"], line["to"], line["reason"]) == (after["run_id"], before["run_id"], "wrong exchange rate")
    assert cli.main(base) == 1  # nothing older is left
    assert cli.main([*base, "--to", after["run_id"]]) == 0 and _published(paths) == newest


def test_a_damaged_or_unknown_copy_changes_nothing(later, tmp_path) -> None:
    done, _ = later
    paths = cli.Paths.under(tmp_path)
    for a, b in ((done.outputs, paths.outputs), (done.powerbi, paths.powerbi), (done.runs, paths.runs)):
        shutil.copytree(a, b)
    live, base = _published(paths), ["rollback", "--base", str(tmp_path)]
    oldest = paths.runs / rollback.available(paths.runs)[0] / manifest.PUBLISHED
    (oldest / "outputs" / "forecast.json").write_text("{}")
    (oldest / "powerbi" / "fct_kpi.csv").unlink()
    with pytest.raises(rollback.RollbackError, match=r"outputs/forecast.json, powerbi/fct_kpi.csv"):
        rollback.rollback(paths.outputs, paths.powerbi, paths.runs, ())
    for wrong in ([], ["--to", "20200101T000000Z"], ["--to", "../outputs"]):
        assert cli.main([*base, *wrong]) == 1
    assert _published(paths) == live and not (paths.runs / rollback.LOG).exists()


# ---------------------------------------------------------------- deletion
def test_a_failed_run_still_deletes_what_is_past_its_limit(tmp_path) -> None:
    paths = cli.Paths.under(tmp_path)
    paths.make()
    old, new = paths.restricted / "quarantine_a.csv", paths.raw / "fx_rates.csv"
    for f in (old, new):
        f.write_text("not a valid export")
    past = (datetime.now(UTC) - timedelta(days=config.SETTINGS["retention"]["raw_days"] + 1)).timestamp()
    os.utime(old, (past, past))
    assert cli.main(["run", "--skip-generate", "--base", str(tmp_path)]) == 1
    assert not old.exists() and new.exists()
