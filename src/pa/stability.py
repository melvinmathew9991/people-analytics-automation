"""Which findings survive a different random seed?

The published results come from one simulated company (seed 42). This runs the same pipeline on several seeds in
temporary folders and records, side by side, the results that the README and model card draw conclusions from.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pa.config import OUTPUTS, SimConfig

log = logging.getLogger(__name__)
SEEDS = (42, 1, 2, 3, 4, 5, 6)


class StabilityError(RuntimeError):
    """The pipeline failed on one of the seeds; the message names it."""


def summarise(seed: int, out: Path) -> dict[str, Any]:
    """The headline results of one finished run."""

    def js(name: str) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((out / name).read_text())
        return found

    att, fair, pay, surv = (
        js(f) for f in ("attrition_metrics.json", "fairness_metrics.json", "pay_equity.json", "survival_metrics.json")
    )
    mob, fc = js("mobility.json"), js("forecast.json")
    groups = {g["group"]: g for g in fair["groups"]}
    return {
        "seed": seed,
        "chosen_model": att["chosen_model"],
        "pr_auc": {k: round(v["pr_auc"], 4) for k, v in att["models"].items()},
        "team_validation": att["team_validation"],
        "calibration_ratio_women": groups["Female"]["calibration_ratio"],
        "calibration_ratio_men": groups["Male"]["calibration_ratio"],
        "chosen_minus_tenure": [round(x, 4) for x in att["chosen_minus_tenure_pr_auc_ci"]],
        "highest_gini": max(att["leakage_gini"].values()),
        "gender_recall_gap": fair["gaps"]["gender_recall_female_minus_male"],
        "age_recall_gap": fair["gaps"]["age_recall_under30_minus_45plus"],
        "pay_flagged": pay["flagged"],
        "pay_planted": pay["planted_flag_categories"],
        "pay_ci_coverage": pay["ci_coverage_rate"],
        "pay_reported": pay["reported"],
        "pay_covered": sum(r["ci_covers_planted"] is True for r in pay["table"]),
        "driver_signs_right": sum(r["same_sign"] for r in surv["recovery"]),
        "driver_cis_covering": sum(r["ci_covers_planted"] for r in surv["recovery"]),
        "promotion_gap": mob["female_log_odds"],
        "promotion_ci_covers": mob["ci_covers_planted"],
        "forecast_best": min(fc["mean_mase"], key=lambda k: float(fc["mean_mase"][k])),
        "forecast_published": fc["published_model"],
        "forecast_coverage": fc["intervals"]["coverage"],
        "forecast_company_coverage": fc["intervals"]["company_coverage"],
    }


def pool_bands(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, float]]:
    """Team bands added up over seeds: predicted against observed exits."""
    pooled: dict[str, dict[str, float]] = {}
    for r in rows:
        for band, b in r["team_validation"]["bands"].items():
            if b["observed_exits"] is None:
                continue  # too few exits to publish in that run
            p = pooled.setdefault(band, {"team_periods": 0, "people": 0, "expected_exits": 0.0, "observed_exits": 0})
            for k in p:
                p[k] = round(p[k] + b[k], 1)
    for p in pooled.values():
        p["expected_rate"] = round(p["expected_exits"] / p["people"], 4)
        p["observed_rate"] = round(p["observed_exits"] / p["people"], 4)
    return pooled


def run(
    seeds: Sequence[int] = SEEDS,
    jobs: int = 3,
    employees: int = SimConfig.n_initial,
    out: Path = OUTPUTS,
    name: str = "stability.json",
    check: Callable[[Sequence[dict[str, Any]]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    threads = str(max(1, (os.cpu_count() or 2) // (2 * jobs)))  # leave half the machine free
    env = {**os.environ, "OMP_NUM_THREADS": threads, "OPENBLAS_NUM_THREADS": threads}

    def one(seed: int) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix=f"pa_seed{seed}_") as tmp:
            cmd = [sys.executable, "-m", "pa", "run", "--base", tmp, "--seed", str(seed), "--employees", str(employees)]
            done = subprocess.run(cmd, env=env, capture_output=True, text=True)
            if done.returncode:
                raise StabilityError(f"seed {seed} failed: {done.stderr[-500:]}")
            log.info("seed %s done", seed)
            return summarise(seed, Path(tmp) / "data" / "outputs")

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(one, seeds))
    result = {"seeds": list(seeds), "employees": employees, "team_bands_pooled": pool_bands(rows), "runs": rows}
    if check:
        result = {"targets": check(rows), **result}
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text(json.dumps(result, indent=2))
    return result
