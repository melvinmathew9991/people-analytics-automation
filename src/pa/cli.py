"""Command line entry point: ``python -m pa run`` executes the monthly pipeline end to end.

Steps: generate -> ingest -> warehouse -> quality -> kpis -> hiring -> models -> powerbi -> alerts -> report.
A run publishes all of its results together at the end. If any step fails, the previous results stay as they were.
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

from pa import config, lock, logs

if TYPE_CHECKING:
    from pa.alerts import Alert

log = logging.getLogger("pa")
P = ParamSpec("P")
R = TypeVar("R")
# in the published folders but made by other commands or by hand: carried over when a run replaces the rest
REAL_DATA = ("opm", "mcg", "marin", "fulton", "fevs", "usajobs")
NOT_FROM_THIS_RUN = (*REAL_DATA, "stability.json", "success_targets.json", "*.pbix", "*.pbit", "*.md")


@dataclass(frozen=True)
class Paths:
    raw: Path = config.RAW
    clean: Path = config.CLEAN
    restricted: Path = config.RESTRICTED
    warehouse: Path = config.WAREHOUSE
    outputs: Path = config.OUTPUTS
    powerbi: Path = config.POWERBI
    failed: Path = config.FAILED_RUN
    runs: Path = config.RUNS

    @classmethod
    def under(cls, base: Path) -> Paths:
        d = base / "data"
        return cls(
            d / "raw",
            d / "clean",
            d / "restricted",
            d / "warehouse" / "people.duckdb",
            d / "outputs",
            d / "powerbi",
            d / "failed_run",
            d / "runs",
        )

    def make(self) -> None:
        for p in (self.raw, self.clean, self.restricted, self.warehouse.parent, self.runs):
            p.mkdir(parents=True, exist_ok=True)


class PipelineError(RuntimeError):
    """A step failed in a way that must stop publication."""


def _step(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def wrap(fn: Callable[P, R]) -> Callable[P, R]:
        def inner(*a: P.args, **k: P.kwargs) -> R:
            t = time.perf_counter()
            log.info("%s ...", name)
            result = fn(*a, **k)
            log.info("%s done in %.1fs", name, time.perf_counter() - t)
            return result

        return inner

    return wrap


def run(
    paths: Paths = Paths(),
    sim: config.SimConfig | None = None,
    generate: bool = True,
    models: bool = True,
    create_issues: bool = False,
    key: bytes | None = None,
    keep_raw: bool = False,
    delete_raw: bool = False,
) -> dict[str, Any]:
    """``keep_raw`` keeps simulated exports, which a successful run deletes; ``delete_raw`` also deletes exports that were supplied."""
    from pa import generator, ingest, retention

    def exports() -> list[str]:
        return [n for n in ingest.SCHEMAS if (paths.raw / n).exists()]

    with lock.only_one(paths.warehouse.parent):
        try:
            if generate and (there := exports()) and generator.simulation(paths.raw, there) is None:
                raise PipelineError(
                    f"{paths.raw} holds exports that were not simulated here, or were changed since: {', '.join(there)}. Nothing was "
                    "overwritten. To use them, add --skip-generate; to simulate, move them away first"
                )
            return _run(paths, sim, generate, models, create_issues, key, keep_raw, delete_raw)
        finally:  # after a failed run too, so files past their limit do not wait for a run that succeeds
            supplied = bool(there := exports()) and generator.simulation(paths.raw, there) is None
            retention.purge(paths.raw, paths.restricted, paths.runs, spare_raw=supplied)


def _run(
    paths: Paths,
    sim: config.SimConfig | None,
    generate: bool,
    models: bool,
    create_issues: bool,
    key: bytes | None,
    keep_raw: bool,
    delete_raw: bool,
) -> dict[str, Any]:
    from pa import alerts, generator, ingest, manifest, publish, retention, warehouse

    started = datetime.now(UTC)
    logs.run_id.set(manifest.run_id(started))
    paths.make()
    publish.recover(paths.outputs, paths.powerbi)  # first, in case the last run was cut off while publishing
    manifest.settle(paths.runs, paths.outputs, paths.powerbi)
    sim = (sim or config.SimConfig()) if generate else None
    summary: dict[str, Any] = {}
    if sim:
        truth = _step("generate")(generator.generate)(sim, config.Planted(), paths.raw)
        summary["generate"] = {"months": len(truth["monthly"]), "defects_injected": truth["defects"]}
    present = [n for n in ingest.SCHEMAS if (paths.raw / n).exists()]  # ingestion reports a missing one
    sim = generator.simulation(paths.raw, present)  # None: real exports, which have no planted effects to compare with
    about = manifest.describe(sim, manifest.hashes(paths.raw, present), started)
    summary["ingest"] = {
        k: v for k, v in _step("ingest")(ingest.run)(paths.raw, paths.clean, paths.restricted, key).items() if k != "issues"
    }
    summary["warehouse"] = _step("warehouse")(warehouse.build)(paths.clean, paths.warehouse)
    check_quality(paths, create_issues)
    summary["quality_passed"] = True
    with publish.staged(paths.outputs, paths.powerbi, keep=NOT_FROM_THIS_RUN) as (outputs, extracts):
        new = replace(paths, outputs=outputs, powerbi=extracts)
        found = build_results(new, models, summary, manifest.pending(paths.runs, about["run_id"]), about["simulation"])
        about["model"] = summary.pop("saved_model", None)
        about |= {"outputs": manifest.hashes(outputs), "powerbi": manifest.hashes(extracts)}
        (outputs / manifest.NAME).write_text(json.dumps(about, indent=2))
    summary["run_id"] = about["run_id"]
    manifest.pending(paths.runs, about["run_id"]).mkdir(exist_ok=True)  # a run without models still keeps its manifest
    manifest.settle(paths.runs, paths.outputs, paths.powerbi)
    if delete_raw or (sim and not keep_raw):  # supplied files may be someone's only copy
        summary["raw_files_deleted"] = len(retention.delete_raw(paths.raw))
    if paths.failed.exists():
        shutil.rmtree(paths.failed)  # the failure it describes is over
    if create_issues:
        alerts.open_issues(found)  # only once the results they point to are published
    return summary


def check_quality(paths: Paths, create_issues: bool) -> None:
    """Stop the run if a data-quality check fails. The report goes to its own folder: published results stay as they are."""
    from pa import alerts, quality

    dq = _step("quality")(quality.run)(paths.warehouse, paths.clean, paths.failed)
    if not dq["passed"]:
        alerts.run(paths.failed, create_issues=create_issues)
        failed = [c["check"] for c in dq["checks"] if not c["passed"]]
        raise PipelineError(f"data-quality checks failed: {failed}; nothing published, see {paths.failed}")


def build_results(
    paths: Paths, models: bool, summary: dict[str, Any], run_folder: Path, simulation: dict[str, Any] | None
) -> list[Alert]:
    from pa import alerts, hiring, kpis, powerbi
    from pa.reports import hrbp_pack

    shutil.copy2(paths.failed / "dq_report.json", paths.outputs / "dq_report.json")
    _step("kpis")(kpis.run)(paths.warehouse, paths.outputs)
    _step("hiring")(hiring.run)(paths.warehouse, paths.outputs)
    if models:
        summary["models"], summary["saved_model"] = run_models(paths, run_folder, simulation)
    summary["powerbi"] = _step("powerbi export")(powerbi.export)(paths.warehouse, paths.outputs, paths.powerbi)
    found = _step("alerts")(alerts.run)(paths.outputs)
    summary["alerts"] = len(found)
    summary["reports"] = [p.name for p in _step("report")(hrbp_pack.render)(paths.outputs, simulated=simulation is not None)]
    return found


def run_models(paths: Paths, run_folder: Path, simulation: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    from pa import manifest
    from pa.models import attrition, fairness, forecast, mobility, monitor, pay_equity, survival
    from pa.models.common import FEATURES, protected, snapshot_frame

    out, db = paths.outputs, paths.warehouse
    planted = config.Planted() if simulation else None
    df = _step("attrition: features")(snapshot_frame)(db)
    res = _step("attrition: train and evaluate")(attrition.train_and_evaluate)(df)
    attrition.save(res, out)
    saved = manifest.save_model(res.model, res.trained_on, run_folder)
    prot = protected(paths.restricted)
    fair = _step("fairness audit")(fairness.run)(res.test, df.loc[res.test.index, FEATURES], prot, out)
    surv = _step("survival")(survival.run)(db, out, planted)
    pay = _step("pay equity")(pay_equity.run)(prot, db, out, planted)
    mob = _step("mobility")(mobility.run)(prot, db, out, planted)
    fc = _step("forecast")(forecast.run)(db, out)
    watch = _step("monitoring")(monitor.run)(df, res.test, paths.runs, simulation, out)
    m = res.metrics
    summary = {
        "attrition_chosen": m["chosen_model"],
        "attrition_pr_auc": {k: round(v["pr_auc"], 4) for k, v in m["models"].items()},
        "gender_proxy_auc": fair["gender_proxy_auc"],
        "pay_flagged": pay["flagged"],
        "forecast_published": fc["published_model"],
        "inputs_drifted": [f["feature"] for f in watch["inputs"]["features"] if f["drifted"]],
    }
    if planted:
        summary["survival_terms_covered"] = int(sum(r["ci_covers_planted"] for r in surv["recovery"]))
        summary["promotion_gap_ci_covers"] = mob["ci_covers_planted"]
    return summary, saved


def run_opm(args: argparse.Namespace) -> int:
    from pa.opm import analyse, source

    try:
        summary = analyse.run(args.start, args.end, download=not args.skip_download, keep_raw=args.keep_raw)
    except analyse.OPMQualityError as exc:
        log.error("%s", exc)
        return 2
    except source.SourceError as exc:
        log.error("OPM source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


def run_mcg(args: argparse.Namespace) -> int:
    from pa import mcg

    try:
        summary = mcg.run(download=not args.skip_download)
    except mcg.MCGError as exc:
        log.error("Montgomery County source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


def run_marin(args: argparse.Namespace) -> int:
    from pa import marin
    from pa.models.leakage import LeakageError

    try:
        summary = marin.run(download=not args.skip_download)
    except LeakageError as exc:
        log.error("Marin County: %s; nothing published", exc)
        return 2
    except marin.MarinError as exc:
        log.error("Marin County source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


def run_fulton(args: argparse.Namespace) -> int:
    from pa import fulton

    try:
        summary = fulton.run(download=not args.skip_download)
    except fulton.FultonError as exc:
        log.error("Fulton County source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


def run_fevs(args: argparse.Namespace) -> int:
    from pa import fevs
    from pa.models.leakage import LeakageError

    try:
        summary = fevs.run(download_first=not args.skip_download)
    except LeakageError as exc:
        log.error("Federal employee survey: %s; nothing published", exc)
        return 2
    except fevs.FEVSError as exc:
        log.error("Federal employee survey source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def run_usajobs(args: argparse.Namespace) -> int:
    from pa import usajobs
    from pa.models.leakage import LeakageError

    try:
        summary = usajobs.run(download_first=not args.skip_download)
    except LeakageError as exc:
        log.error("Federal job announcements: %s; nothing published", exc)
        return 2
    except usajobs.USAJobsError as exc:
        log.error("Federal job announcements source error: %s", exc)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def run_verify(args: argparse.Namespace) -> int:
    from pa import manifest

    paths = Paths.under(args.base) if args.base else Paths()
    try:
        found = manifest.verify(paths.outputs, paths.powerbi, paths.runs)
    except manifest.ManifestError as exc:
        log.error("%s", exc)
        return 1
    print(json.dumps(found, indent=2))
    return 1 if found["changed"] else 0


def run_rollback(args: argparse.Namespace) -> int:
    from pa import manifest, rollback

    paths = Paths.under(args.base) if args.base else Paths()
    if args.list:
        print(json.dumps(rollback.available(paths.runs), indent=2))
        return 0
    try:
        with lock.only_one(paths.warehouse.parent):
            done = rollback.rollback(paths.outputs, paths.powerbi, paths.runs, NOT_FROM_THIS_RUN, args.to, args.reason)
            changed = manifest.verify(paths.outputs, paths.powerbi, paths.runs)["changed"]
    except (lock.BusyError, rollback.RollbackError, manifest.ManifestError) as exc:
        log.error("%s", exc)
        return 1
    print(json.dumps(done | {"changed": changed}, indent=2))
    return 1 if changed else 0


def run_purge(args: argparse.Namespace) -> int:
    from pa import retention

    paths = Paths.under(args.base) if args.base else Paths()
    print(json.dumps(retention.purge(paths.raw, paths.restricted, paths.runs, dry_run=args.dry_run), indent=2))
    return 0


def run_stability(args: argparse.Namespace) -> int:
    from pa import stability, targets

    try:
        if args.targets:
            result = stability.run(targets.SEEDS, args.jobs, name="success_targets.json", check=targets.check)
        else:
            result = stability.run(args.seeds, args.jobs, args.employees)
    except stability.StabilityError as exc:
        log.error("%s", exc)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pa", description="People analytics pipeline")
    parser.add_argument("--json-logs", action="store_true", help="one JSON object per log line; goes before the command")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the monthly pipeline")
    r.add_argument("--base", type=Path, help="write all data under this folder instead of ./data")
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--employees", type=int, default=config.SimConfig.n_initial, help="initial headcount to simulate")
    r.add_argument(
        "--through",
        metavar="YYYY-MM",
        help="last month to cover, or 'latest' for the latest full month (default: the frozen reference window, to 2026-09)",
    )
    r.add_argument("--defects", action="store_true", help="inject known data defects (negative control)")
    r.add_argument("--skip-generate", action="store_true", help="use the raw exports already in place")
    r.add_argument("--skip-models", action="store_true")
    r.add_argument("--keep-raw", action="store_true", help="keep the simulated exports; by default a successful run deletes them")
    r.add_argument("--delete-raw", action="store_true", help="after a successful run, delete exports you supplied as well")
    r.add_argument("--create-issues", action="store_true", help="open a GitHub issue per alert (needs gh)")
    o = sub.add_parser("opm", help="real-data track: US federal workforce data from OPM (data.opm.gov)")
    o.add_argument("--start", default="2021-10", help="first month, YYYY-MM (default: same window as the synthetic run)")
    o.add_argument("--end", default=None, help="last month, YYYY-MM (default: latest published)")
    o.add_argument("--skip-download", action="store_true", help="use the cached aggregates only; no network")
    o.add_argument("--keep-raw", action="store_true", help="keep the record-level files after aggregating (not recommended)")
    mc = sub.add_parser("mcg", help="real-data pay-equity check: Montgomery County, MD employee salaries")
    mc.add_argument("--skip-download", action="store_true", help="use the cached yearly files only; no network")
    fu = sub.add_parser("fulton", help="real-data vacancies and separations: Fulton County, GA positions")
    fu.add_argument("--skip-download", action="store_true", help="use the cached files only")
    ma = sub.add_parser("marin", help="real-data attrition check: Marin County, CA employee records")
    ma.add_argument("--skip-download", action="store_true", help="use the cached files only; no network")
    fe = sub.add_parser("fevs", help="real-data engagement and intention to leave: US federal employee survey")
    fe.add_argument("--skip-download", action="store_true", help="use the cached files only; no network")
    us = sub.add_parser("usajobs", help="real-data hiring: US federal job announcements and their outcome")
    us.add_argument("--skip-download", action="store_true", help="use the cached files only; no network")
    v = sub.add_parser("verify", help="check the published files against their manifest and show where they came from")
    v.add_argument("--base", type=Path, help="folder a run was written to instead of ./data")
    pu = sub.add_parser("purge", help="delete raw exports, refused rows and saved runs that are past their time limit")
    pu.add_argument("--base", type=Path, help="folder a run was written to instead of ./data")
    pu.add_argument("--dry-run", action="store_true", help="list what would be deleted")
    ro = sub.add_parser("rollback", help="publish the results of an earlier run again, all of them or none")
    ro.add_argument("--base", type=Path, help="folder a run was written to instead of ./data")
    ro.add_argument("--to", metavar="RUN_ID", help="the run to go back to (default: the one before the live run)")
    ro.add_argument("--reason", default="", help="why, for the record in data/runs/rollbacks.jsonl")
    ro.add_argument("--list", action="store_true", help="list the runs that can be restored")
    s = sub.add_parser("stability", help="re-run the synthetic pipeline on several seeds and compare the findings")
    s.add_argument("--seeds", type=int, nargs="+", default=[42, 1, 2, 3, 4, 5, 6])
    s.add_argument("--targets", action="store_true", help="run the ten seeds of docs/success-metrics.md and report each target")
    s.add_argument("--jobs", type=int, default=3, help="runs at the same time (each needs about 2 GB of memory)")
    s.add_argument("--employees", type=int, default=config.SimConfig.n_initial)
    args = parser.parse_args(argv)
    if args.json_logs:
        logging.basicConfig(level=logging.INFO, handlers=[logs.json_handler()])
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    if args.cmd == "opm":
        return run_opm(args)
    if args.cmd == "mcg":
        return run_mcg(args)
    if args.cmd == "fulton":
        return run_fulton(args)
    if args.cmd == "marin":
        return run_marin(args)
    if args.cmd == "fevs":
        return run_fevs(args)
    if args.cmd == "usajobs":
        return run_usajobs(args)
    if args.cmd == "stability":
        return run_stability(args)
    if args.cmd == "verify":
        return run_verify(args)
    if args.cmd == "rollback":
        return run_rollback(args)
    if args.cmd == "purge":
        return run_purge(args)

    paths = Paths.under(args.base) if args.base else Paths()
    try:
        months = config.months_through(args.through) if args.through else config.REFERENCE_MONTHS
    except ValueError as exc:
        parser.error(f"--through: {exc}")
    sim = replace(config.SimConfig(), seed=args.seed, n_initial=args.employees, months=months, inject_defects=args.defects)
    try:
        summary = run(
            paths,
            sim,
            generate=not args.skip_generate,
            models=not args.skip_models,
            create_issues=args.create_issues,
            keep_raw=args.keep_raw,
            delete_raw=args.delete_raw,
        )
    except lock.BusyError as exc:
        log.error("%s", exc)
        return 1
    except PipelineError as exc:
        log.error("%s", exc)
        return 2
    except Exception:  # last-resort guard so CI shows one clear failure
        log.exception("pipeline failed")
        return 1
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
