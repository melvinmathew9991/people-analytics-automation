"""All-or-nothing publication: whatever fails, the previous results stay complete and unchanged."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from pa import alerts, cli, config, hiring, kpis, powerbi, publish, warehouse
from pa.models import attrition, fairness, forecast, mobility, pay_equity, survival
from pa.reports import hrbp_pack


def _state(*folders: Path) -> dict[str, str]:
    return {
        f"{d.name}/{f.relative_to(d).as_posix()}": hashlib.sha256(f.read_bytes()).hexdigest()
        for d in folders
        for f in d.rglob("*")
        if f.is_file()
    }


def _live(tmp_path: Path) -> tuple[Path, Path]:
    a, b = tmp_path / "outputs", tmp_path / "powerbi"
    for d in (a, b):
        d.mkdir()
        (d / "result.txt").write_text("old")
    (a / "opm").mkdir()
    (a / "opm" / "k.txt").write_text("other command")
    (b / "report.pbix").write_text("made by hand")
    return a, b


def _leftovers(tmp_path: Path) -> list[str]:
    return [p.name for p in tmp_path.iterdir() if p.name.startswith(".")]


def test_success_replaces_everything_but_other_commands_files(tmp_path) -> None:
    a, b = _live(tmp_path)
    (a / "stale.txt").write_text("from an older version")
    with publish.staged(a, b, keep=cli.NOT_FROM_THIS_RUN) as (sa, sb):
        (sa / "result.txt").write_text("new")
        (sb / "result.txt").write_text("new")
        assert (a / "result.txt").read_text() == "old"  # nothing is visible until the end
    assert (a / "result.txt").read_text() == (b / "result.txt").read_text() == "new"
    assert not (a / "stale.txt").exists()
    assert (a / "opm" / "k.txt").exists() and (b / "report.pbix").exists()
    assert _leftovers(tmp_path) == []


def test_first_publication_and_failure_before_it(tmp_path) -> None:
    out = tmp_path / "data" / "outputs"
    with pytest.raises(ValueError, match="boom"), publish.staged(out) as (new,):
        (new / "x").write_text("half")
        raise ValueError("boom")
    assert not out.exists() and _leftovers(out.parent) == []
    with publish.staged(out) as (new,):
        (new / "x").write_text("done")
    assert (out / "x").read_text() == "done"


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_failure_during_the_swap_puts_everything_back(monkeypatch, tmp_path, fail_at) -> None:
    a, b = _live(tmp_path)
    before, calls, real = _state(a, b), [], publish._rename

    def flaky(src: Path, dest: Path) -> None:
        calls.append(src)
        if len(calls) == fail_at:
            raise PermissionError("file in use")
        real(src, dest)

    monkeypatch.setattr(publish, "_rename", flaky)
    with pytest.raises(PermissionError), publish.staged(a, b) as staging:
        for s in staging:
            (s / "result.txt").write_text("new")
    assert _state(a, b) == before and _leftovers(tmp_path) == []


@pytest.mark.parametrize("moves", [0, 1, 2, 3, 4])
def test_a_crash_during_the_swap_is_repaired_by_the_next_run(tmp_path, moves) -> None:
    """Rebuild by hand what a power cut would leave after ``moves`` of the four renames, then recover."""
    a, b = _live(tmp_path)
    before = _state(a, b)
    (tmp_path / ".outputs.publishing").write_text(json.dumps(["outputs", "powerbi"]))
    for d in (a, b):
        publish._side(d, "staging").mkdir()
        (publish._side(d, "staging") / "result.txt").write_text("new")
    steps = [(a, publish._side(a, "previous")), (b, publish._side(b, "previous")),
             (publish._side(a, "staging"), a), (publish._side(b, "staging"), b)]  # fmt: skip
    for src, dest in steps[:moves]:
        src.rename(dest)
    publish.recover(a, b)
    assert _state(a, b) == before
    with publish.staged(a, b):
        pass
    assert _leftovers(tmp_path) == []


def test_a_locked_file_gives_a_clear_error(monkeypatch, tmp_path) -> None:
    def locked(*a: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(publish.time, "sleep", lambda s: None)
    monkeypatch.setattr(Path, "rename", locked)
    with pytest.raises(PermissionError, match="close programs"):
        publish._rename(tmp_path / "a", tmp_path / "b")


STEPS = [
    (warehouse, "build"), (kpis, "run"), (hiring, "run"), (attrition, "train_and_evaluate"), (fairness, "run"), (survival, "run"),
    (pay_equity, "run"), (mobility, "run"), (forecast, "run"), (powerbi, "export"), (alerts, "run"), (hrbp_pack, "render"),
]  # fmt: skip


def test_a_failure_at_any_step_leaves_the_previous_results(pipeline, monkeypatch, tmp_path) -> None:
    """Fail each step in turn. Steps before the failing one are replaced by a file write, to keep this quick."""
    done, _ = pipeline
    paths = cli.Paths.under(tmp_path)
    for src, dest in ((done.raw, paths.raw), (done.outputs, paths.outputs), (done.powerbi, paths.powerbi)):
        shutil.copytree(src, dest)
    before, issues = _state(paths.outputs, paths.powerbi), []
    monkeypatch.setattr(alerts, "open_issues", lambda found, **k: issues.append(found))
    monkeypatch.setattr(cli, "run_models", lambda p, *_: (_models(p), None))

    def _models(p: cli.Paths) -> dict[str, object]:
        for module, name in STEPS[3:9]:
            getattr(module, name)(None, out=p.outputs)
        return {}

    def boom(*a: object, **k: object) -> None:
        raise RuntimeError("forced failure")

    def write(*a: object, **k: object) -> list[object]:
        out = next((x for x in [*a, *k.values()] if isinstance(x, Path) and "staging" in str(x)), None)
        if out:
            (out / "kpi_unit_month.parquet").write_text("half-written result of a run that fails later")
        return []

    for i, (module, name) in enumerate(STEPS):
        with monkeypatch.context() as m:
            for earlier, step in STEPS[1:i]:
                m.setattr(earlier, step, write)
            m.setattr(module, name, boom)
            with pytest.raises(RuntimeError, match="forced failure"):
                cli.run(paths, generate=False, create_issues=True, key=b"test-only-key")
        assert _state(paths.outputs, paths.powerbi) == before, name
        assert _leftovers(paths.outputs.parent) == [], name
    assert issues == []  # no alert is raised for results nobody can see


def test_failed_quality_check_keeps_results_and_reports_separately(pipeline, tmp_path) -> None:
    done, _ = pipeline
    paths = cli.Paths.under(tmp_path)
    shutil.copytree(done.outputs, paths.outputs)
    shutil.copytree(done.powerbi, paths.powerbi)
    before = _state(paths.outputs, paths.powerbi)
    bad = replace(config.SimConfig(), n_initial=600, seed=3, inject_defects=True)
    with pytest.raises(cli.PipelineError):
        cli.run(paths, bad, models=False, key=b"test-only-key")
    assert _state(paths.outputs, paths.powerbi) == before
    assert json.loads((paths.failed / "dq_report.json").read_text())["passed"] is False
    assert [a["rule"] for a in json.loads((paths.failed / "alerts.json").read_text())] == ["data_quality"]
