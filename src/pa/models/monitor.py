"""Has the data or the model drifted? Three checks on every run, written to ``monitoring.json``; ``alerts.py`` raises the alerts.

1. Inputs: each model feature now against the same month a year ago. The same month, because reviews and surveys follow the
   calendar; a year ago and not the training period, because features such as time since promotion grow with the history.
2. Model: expected against observed exits, and ranking, on each test snapshot, using a model that never saw them.
3. Predictions: what an earlier run published against the exits of the six months that followed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import binom
from sklearn.metrics import roc_auc_score

from pa import manifest
from pa.config import SETTINGS
from pa.models.common import FEATURES, cluster_bootstrap
from pa.suppress import is_small, suppress_counts

NAME = "monitoring.json"
TEAM_RISK = "attrition_team_risk.parquet"
HORIZON: int = SETTINGS["attrition"]["embargo_months"]
_CFG: dict[str, Any] = SETTINGS["monitoring"]
PSI_LIMIT: float = _CFG["psi_limit"]
REVIEWED: dict[str, float] = _CFG["reviewed_psi_limits"]
LOW, HIGH = float(_CFG["calibration_low"]), float(_CFG["calibration_high"])


def psi(before: pd.Series, now: pd.Series) -> float:
    """Population stability index: 0 for the same distribution. Numbers go into ten equal groups of ``before``; missing is a group."""
    if isinstance(before.dtype, pd.CategoricalDtype) or before.dtype == object:
        groups = [s.astype(object).where(s.notna(), "missing").astype(str) for s in (before, now)]
    else:
        edges = np.unique(before.dropna().quantile(np.linspace(0.1, 0.9, 9)))
        groups = [pd.Series(np.where(s.isna(), -1, np.searchsorted(edges, s.fillna(0)))) for s in (before, now)]
    a, b = (g.value_counts(normalize=True) for g in groups)
    every = a.index.union(b.index)
    a, b = (x.reindex(every, fill_value=0).clip(lower=1e-4) for x in (a, b))
    return float(((b - a) * np.log(b / a)).sum())


def input_drift(df: pd.DataFrame) -> dict[str, Any]:
    last = int(df["month_idx"].max())
    now, before = df[df["month_idx"] == last], df[df["month_idx"] == last - 12]
    rows = []
    for f in FEATURES:
        if f != "month_of_year":  # the same by construction
            value, limit = psi(before[f], now[f]), REVIEWED.get(f, PSI_LIMIT)
            rows.append({"feature": f, "psi": round(value, 4), "limit": limit, "drifted": value > limit})
    return {"month": _month(now), "compared_with": _month(before), "features": rows}


def model_drift(test: pd.DataFrame) -> dict[str, Any]:
    """``test`` holds one score ``p`` per person and test snapshot, from a model trained only on earlier months."""
    rows: list[dict[str, Any]] = []
    for _, g in test.groupby("month_idx"):
        y, p = g["label"].to_numpy(), g["p"].to_numpy()
        exits = int(y.sum())
        shown = not is_small(exits) and exits > 0
        rows.append(
            {
                "month": _month(g),
                "people": int(len(g)),
                "expected_exits": round(float(p.sum()), 1),
                "observed_exits": exits if shown else None,
                "expected_over_observed": round(float(p.sum()) / exits, 3) if shown else None,
                "roc_auc": round(float(roc_auc_score(y, p)), 4) if shown else None,
            }
        )
    outside = [r["expected_over_observed"] is not None and not LOW <= r["expected_over_observed"] <= HIGH for r in rows]
    last = test["month_idx"].max()
    recent, earlier = test[test["month_idx"] == last], test[test["month_idx"] < last]
    found: dict[str, Any] = {
        "snapshots": rows,
        "calibration_limits": [LOW, HIGH],
        "calibration_drifted": outside[-1],
        "calibration_drifted_twice": all(outside[-2:]) and len(outside) > 1,
        "ranking_reference": None,
        "ranking_ci": None,
        "ranking_drifted": False,
    }
    if rows[-1]["roc_auc"] is not None and earlier["label"].nunique() == 2:
        y, p = recent["label"].to_numpy(), recent["p"].to_numpy()
        reference = float(roc_auc_score(earlier["label"], earlier["p"]))
        lo, hi = cluster_bootstrap(recent["pid"].to_numpy(), lambda i: roc_auc_score(y[i], p[i]))
        found |= {"ranking_reference": round(reference, 4), "ranking_ci": [round(lo, 4), round(hi, 4)]}
        found["ranking_drifted"] = hi < reference
    return found


def earlier_predictions(runs: Path, simulation: dict[str, Any] | None) -> dict[pd.Timestamp, tuple[str, pd.DataFrame]]:
    """Published team risk by the month it was made for, from the run folders. The latest run wins; other companies are left out."""

    def company(sim: dict[str, Any] | None) -> dict[str, Any] | None:
        return {k: v for k, v in sim.items() if k != "months"} if sim else None

    found = {}
    for folder in sorted(runs.glob("[0-9]*T*Z")):
        file, about = folder / manifest.PUBLISHED / "outputs" / TEAM_RISK, folder / manifest.NAME
        if not file.exists() or not about.exists():
            continue
        m = json.loads(about.read_text())
        if company(m["simulation"]) != company(simulation):
            continue
        if manifest.sha256(file) != m["outputs"][TEAM_RISK]:
            raise manifest.ManifestError(f"{file} has been changed since it was published")
        table = pd.read_parquet(file)
        found[pd.Timestamp(table["as_of"].iloc[0])] = (m["run_id"], table)
    return found


def compare(df: pd.DataFrame, made: pd.Timestamp, run_id: str, table: pd.DataFrame) -> dict[str, Any]:
    """Expected against actual voluntary exits in the six months after ``made``.

    A team's exits are nearly always too few to publish, so they are given per risk band, plus the number of teams that landed
    outside the range chance allows.
    """
    then = df[df["month"] == made]
    actual = then.groupby("org_unit", observed=True)["label"].agg(["sum", "size"])
    t = table.set_index("org_unit").join(actual, how="left").fillna({"sum": 0, "size": 0})
    known = t["expected_exits_6m"].notna()
    t["band"] = t["band"].where(known, "suppressed")
    shown = t[known]
    low, high = (binom.ppf(q, shown["headcount"].astype(int), shown["expected_rate_6m"].astype(float)) for q in (0.025, 0.975))
    bands = t.groupby("band").agg(
        teams=("sum", "size"), people=("headcount", "sum"), expected=("expected_exits_6m", "sum"), n=("sum", "sum")
    )
    # the company's exits are published, so a hidden band could be worked out from the others
    bands["observed"] = suppress_counts(bands.assign(all=0), ["n"], ["all"])["n"]
    expected, observed = float(shown["expected_exits_6m"].sum()), int(shown["sum"].sum())
    rest = int(then["label"].sum()) - observed  # exits of the teams too small to show
    clear = observed > 0 and not is_small(observed) and not is_small(rest)
    ratio = round(expected / observed, 3) if clear else None
    return {
        "run_id": run_id,
        "made_for": f"{made:%Y-%m}",
        "until": f"{made + pd.DateOffset(months=HORIZON):%Y-%m}",
        "expected_exits": round(expected, 1),
        "observed_exits": observed if clear else None,
        "expected_over_observed": ratio,
        "drifted": ratio is not None and not LOW <= ratio <= HIGH,
        "bands": {
            str(b): {
                "teams": int(r["teams"]),
                "people": int(r["people"]),
                "expected_exits": round(float(r["expected"]), 1),
                "observed_exits": None if pd.isna(r["observed"]) else int(r["observed"]),
            }
            for b, r in bands.iterrows()
            if b != "suppressed"
        },
        "teams_compared": int(len(shown)),
        "teams_outside_range": int(((shown["sum"] < low) | (shown["sum"] > high)).sum()),
    }


def run(df: pd.DataFrame, test: pd.DataFrame, runs: Path, simulation: dict[str, Any] | None, out: Path) -> dict[str, Any]:
    last = df["month"].max()
    earlier = earlier_predictions(runs, simulation)
    due = [m for m in earlier if m + pd.DateOffset(months=HORIZON) <= last]
    waiting = [m for m in earlier if m not in due] + [last]  # this run's own predictions come true last
    found = {
        "inputs": input_drift(df),
        "model": model_drift(test),
        "predictions": compare(df, max(due), *earlier[max(due)]) if due else None,
        "next_comparison": f"{min(waiting) + pd.DateOffset(months=HORIZON):%Y-%m}",
    }
    (out / NAME).write_text(json.dumps(found, indent=2))
    return found


def _month(rows: pd.DataFrame) -> str:
    return f"{rows['month'].iloc[0]:%Y-%m}"
